#!/usr/bin/env bash
# Builds and runs the bidirectional APRS iGate described in
# docs/design/design-and-prototype.md, driven by igate.conf. See README.md and docs/ for full
# setup instructions.
#
# Usage (every command takes an optional [config-file], default igate.conf):
#   ./deploy_igate.sh config [file]   Parse, validate, and print the resolved
#                                     config (like `docker-compose config`).
#   ./deploy_igate.sh build [file]    docker mode: build the image.
#                                     bare-metal mode: install direwolf/hamlib.
#   ./deploy_igate.sh up [file]       Render direwolf.conf and start it, plus the
#                                     LAN web monitor if WEB_MONITOR = yes.
#   ./deploy_igate.sh down [file]     Stop it, and the web monitor.
#   ./deploy_igate.sh restart [file]  down, then up.
#   ./deploy_igate.sh status [file]   Is it running; also writes run/status.html.
#   ./deploy_igate.sh logs [file]     Follow the raw Direwolf log.
#   ./deploy_igate.sh monitor [file]  Follow the log annotated: what was heard,
#                                     what was gated to RF, what was dropped.
#   ./deploy_igate.sh uninstall [file] Tear down to a zero state. docker mode:
#                                     stop/remove container + image. bare-metal
#                                     mode: stop processes, remove the direwolf
#                                     package (installed just for this), leave
#                                     hamlib/alsa-utils (shared with other ham
#                                     radio software — see docs/build/quickstarts.md).
#
#   ./deploy_igate.sh audio [file]    Mixer ranges and received levels.
#   ./deploy_igate.sh is-running [file] Exit 0 if up; no side effects.
#   ./deploy_igate.sh watchdog [file]   Restart the gateway if the radio moved,
#                                       was replugged, or its USB device reset.
#
# Settings are resolved from layers, lowest priority first; each overrides only
# the keys it sets (see load_and_resolve, and `config` for what came from where):
#
#   1. radios/<RADIO>.conf   how to drive the radio      hardware keys only
#   2. igate.conf            the station                 any key
#   3. igate.local.conf      one machine (gitignored)    DEPLOY_MODE, RADIO,
#                                                        WEB_*, DEVICE_WAIT,
#                                                        hardware keys only
#   4. igate.secrets         APRS-IS passcode            IGLOGIN_PASSCODE only
#   5. environment           IGATE_MODE, IGATE_PASSCODE  one key each
#
# The whitelist, beacon, callsign, APRS-IS login and transmit path can only come
# from igate.conf. A profile or local file that sets them is refused, so which
# radio or which machine runs the gateway never changes what it transmits. A
# config with no RADIO keeps its hardware keys inline, as every config did before
# profiles existed, and still works unchanged.
#
# The APRS-IS passcode is never required to live in igate.conf. It is
# resolved in this order (highest priority first): the IGATE_PASSCODE
# environment variable, then igate.secrets next to this script (gitignored),
# then IGLOGIN_PASSCODE in the config file itself. See docs/use/configuration.md, "The passcode".

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_CONFIG="${SCRIPT_DIR}/igate.conf"
SECRETS_FILE="${SCRIPT_DIR}/igate.secrets"
LOCAL_CONFIG="${SCRIPT_DIR}/igate.local.conf"
RUN_DIR="${SCRIPT_DIR}/run"
RENDERED_CONF="${RUN_DIR}/direwolf.conf"
STATUS_HTML="${RUN_DIR}/status.html"

IMAGE_NAME="aprs-igate:latest"
CONTAINER_NAME="aprs-igate"
NETWORK_NAME="aprs-igate-net"
NETWORK_SUBNET="172.28.7.0/29"

BARE_DIREWOLF_PID="${RUN_DIR}/direwolf.pid"
BARE_RIGCTLD_PID="${RUN_DIR}/rigctld.pid"
BARE_LOG="${RUN_DIR}/direwolf.log"

# Written by `up`, removed by `down`: it is how `watchdog` tells "stopped
# because the radio fell over" from "stopped because someone stopped it". Lives
# on the Pi's run/ tmpfs, so a reboot clears it and the boot-time `up` writes it
# again.
WANTED_MARKER="${RUN_DIR}/wanted"
WATCHDOG_STATE="${RUN_DIR}/watchdog.state"

WEB_PID="${RUN_DIR}/igate-web.pid"
WEB_LOG="${RUN_DIR}/igate-web.log"

declare -A CFG
MODE=""

# --- config file parsing (plain "key = value", # comments, blank lines) ---
# Emits one "key<TAB>value" line per setting. A comment runs from the first # to
# the end of the line, so a value can never contain one.
#
# Trimming is done with parameter expansion rather than sed. With three sed
# processes per line, loading the layers cost over a thousand process starts,
# several seconds of CPU on a Pi 3A+ — paid by every `config`, every `up`, and
# every poll the web monitor makes.
_parse_conf() {
  local file="$1" line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line#"${line%%[![:space:]]*}"}"     # leading whitespace
    line="${line%"${line##*[![:space:]]}"}"     # trailing whitespace
    [[ -z "$line" || "$line" != *"="* ]] && continue
    key="${line%%=*}"
    key="${key%"${key##*[![:space:]]}"}"
    val="${line#*=}"
    val="${val#"${val%%[![:space:]]*}"}"
    printf '%s\t%s\n' "$key" "$val"
  done < "$file"
}

# Every setting is applied through here, so the provenance `config` reports is
# exact: CFG_SRC holds the layer that supplied each key's final value, and
# CFG_OVERRIDDEN the full chain for any key more than one layer set.
_set_key() {  # key value source-label
  local key="$1" val="$2" src="$3"
  if [[ -n "${CFG_SRC[$key]:-}" && "${CFG_SRC[$key]}" != "$src" ]]; then
    CFG_OVERRIDDEN[$key]="${CFG_OVERRIDDEN[$key]:-${CFG_SRC[$key]}} -> ${src}"
  fi
  CFG["$key"]="$val"
  CFG_SRC["$key"]="$src"
}

# An unrestricted layer: the main config may set anything.
load_config() {  # file [source-label]
  local file="$1" label="${2:-$(basename "$1")}" key val
  [[ -f "$file" ]] || { echo "Config file not found: $file" >&2; exit 1; }
  while IFS=$'\t' read -r key val; do
    _set_key "$key" "$val" "$label"
  done < <(_parse_conf "$file")
}

# igate.secrets holds the passcode and nothing else. It is gitignored, so any
# other key in it would override the committed config invisibly — including the
# whitelist. Other keys are ignored and reported by `config`.
apply_secrets() {
  local key val ignored=""
  if [[ -f "$SECRETS_FILE" ]]; then
    while IFS=$'\t' read -r key val; do
      if [[ "$key" == IGLOGIN_PASSCODE ]]; then
        _set_key "$key" "$val" igate.secrets
      else
        ignored+="$key "
      fi
    done < <(_parse_conf "$SECRETS_FILE")
    if [[ -n "$ignored" ]]; then
      LAYER_WARNINGS+="igate.secrets: ignored keys other than IGLOGIN_PASSCODE: ${ignored}"$'\n'
    fi
  fi
  if [[ -n "${IGATE_PASSCODE:-}" ]]; then
    _set_key IGLOGIN_PASSCODE "$IGATE_PASSCODE" "IGATE_PASSCODE environment variable"
  fi
}

# IGATE_MODE, when set, is the top layer for DEPLOY_MODE.
resolve_mode() {
  if [[ -n "${IGATE_MODE:-}" ]]; then
    _set_key DEPLOY_MODE "$IGATE_MODE" "IGATE_MODE environment variable"
  fi
  MODE="${CFG[DEPLOY_MODE]:-docker}"
  [[ -n "${CFG_SRC[DEPLOY_MODE]:-}" ]] || CFG_SRC[DEPLOY_MODE]="built-in default"
  case "$MODE" in
    docker|bare-metal) ;;
    *)
      echo "Invalid mode '$MODE' (DEPLOY_MODE, from ${CFG_SRC[DEPLOY_MODE]})." >&2
      echo "Must be 'docker' or 'bare-metal'." >&2
      exit 1
      ;;
  esac
}

CONFIG_IN_USE=""
RADIO_PROFILE=""
LOCAL_CONFIG_IN_USE=""
LAYER_ERRORS=""
LAYER_WARNINGS=""

declare -A CFG_SRC=()
declare -A CFG_OVERRIDDEN=()

# Which keys each restricted layer may set. Transmit policy — the whitelist,
# beacon, callsign, APRS-IS login and transmit path — is on neither list, so it
# can only ever come from the main config.
declare -A PROFILE_KEY_OK=() LOCAL_KEY_OK=()
for _k in RADIO_DESCRIPTION CAT PTT_METHOD RIG_MODEL CAT_DEVICE CAT_BAUD \
          PTT_DEVICE PTT_TYPE CM108_DEVICE CM108_GPIO USB_ID \
          ACHANNELS ADEVICE AUDIO_RATE MIXER_TX_CONTROL \
          MIXER_RX_CONTROL MIXER_AGC_CONTROL TX_AUDIO_LEVEL RX_AUDIO_LEVEL \
          DISABLE_AGC RADIO_SET_ON_UP RADIO_FREQ RADIO_MODE RADIO_PASSBAND; do
  PROFILE_KEY_OK[$_k]=1
  LOCAL_KEY_OK[$_k]=1
done
unset _k
# The local file describes a machine, so it may also say how that machine runs
# the gateway, which radio is attached to it, whether and where it serves the
# web monitor, and how long `up` waits for the radio's devices to appear.
for _k in DEPLOY_MODE RADIO WEB_MONITOR WEB_PORT WEB_BIND DEVICE_WAIT RF_QUIET_MINUTES; do
  LOCAL_KEY_OK[$_k]=1
done
unset _k

available_radios() {
  local f names=""
  for f in "${SCRIPT_DIR}"/radios/*.conf; do
    [[ -f "$f" ]] && names+="$(basename "$f" .conf) "
  done
  echo "${names:-(none found in ${SCRIPT_DIR}/radios)}"
}

# A restricted layer: allowed keys are applied, anything else is collected into
# LAYER_ERRORS, which validate_config refuses to proceed with. Allowed keys load
# even when forbidden ones are present, so a local file with a stray
# WHITELIST_CALLS still tells `down` the machine runs bare-metal.
load_layer() {  # file label allowlist-array-name reason
  local file="$1" label="$2" reason="$4" key val bad=""
  local -n _allowed="$3"
  while IFS=$'\t' read -r key val; do
    if [[ -n "${_allowed[$key]:-}" ]]; then
      _set_key "$key" "$val" "$label"
    else
      bad+="$key "
    fi
  done < <(_parse_conf "$file")
  if [[ -n "$bad" ]]; then
    LAYER_ERRORS+="Config: ${label} sets keys it may not: ${bad}— ${reason}"$'\n'
  fi
  return 0
}

load_and_resolve() {
  local file="${1:-$DEFAULT_CONFIG}"
  local main_label; main_label="$(basename "$file")"
  CONFIG_IN_USE="$file"
  RADIO_PROFILE=""; LOCAL_CONFIG_IN_USE=""; LAYER_WARNINGS=""

  # Pass 1 only settles RADIO. The main config names the station's radio and the
  # local file may name another for this machine, and the profile cannot be
  # loaded until that is decided.
  CFG=(); CFG_SRC=(); CFG_OVERRIDDEN=(); LAYER_ERRORS=""
  load_config "$file" "$main_label"
  if [[ -f "$LOCAL_CONFIG" ]]; then
    load_layer "$LOCAL_CONFIG" igate.local.conf LOCAL_KEY_OK "."
  fi
  local radio="${CFG[RADIO]:-}"

  # Pass 2 applies every layer from scratch, lowest priority first. A problem in
  # a layer is recorded rather than fatal: validate_config refuses to render or
  # start with one, but commands that do not need the radio — `down` above all —
  # must still work, so a mistyped RADIO can never leave a transmitter running
  # that this script cannot stop.
  CFG=(); CFG_SRC=(); CFG_OVERRIDDEN=(); LAYER_ERRORS=""

  # Layer 1: the radio profile.
  if [[ -n "$radio" ]]; then
    local profile="${SCRIPT_DIR}/radios/${radio}.conf"
    if [[ ! "$radio" =~ ^[a-z0-9][a-z0-9._-]*$ ]]; then
      LAYER_ERRORS+="Config: RADIO = '${radio}' is not a valid profile name (lower-case letters, digits, '.', '_', '-')."$'\n'
    elif [[ ! -f "$profile" ]]; then
      LAYER_ERRORS+="Config: RADIO = '${radio}', but ${profile} does not exist. Available: $(available_radios)"$'\n'
    else
      load_layer "$profile" "radios/${radio}.conf" PROFILE_KEY_OK \
        "a radio profile holds hardware settings only."
      RADIO_PROFILE="$profile"
    fi
  fi

  # Layer 2: the station.
  load_config "$file" "$main_label"

  # Layer 3: this machine.
  if [[ -f "$LOCAL_CONFIG" ]]; then
    load_layer "$LOCAL_CONFIG" igate.local.conf LOCAL_KEY_OK \
      "igate.local.conf may set only DEPLOY_MODE, RADIO, WEB_MONITOR, WEB_PORT, WEB_BIND, DEVICE_WAIT, RF_QUIET_MINUTES and hardware keys."
    LOCAL_CONFIG_IN_USE="$LOCAL_CONFIG"
  fi

  # Layers 4 and 5: the passcode, then the environment.
  apply_secrets
  resolve_mode

  # What the radio can do. Everything downstream branches on these rather than on
  # the profile's name, so another radio is another profile rather than more code.
  # Unset means the FTX-1 behavior this project has always had, which is exactly
  # what a config without RADIO needs.
  if [[ -z "${CFG[CAT]:-}" ]]; then
    CFG[CAT]=hamlib; CFG_SRC[CAT]="built-in default"
  fi
  if [[ -z "${CFG[PTT_METHOD]:-}" ]]; then
    CFG[PTT_METHOD]=rig; CFG_SRC[PTT_METHOD]="built-in default"
  fi

  ADEVICE_AUTO_NOTE=""
  resolve_auto_adevice
}

require() {
  local name="$1" placeholder="${2:-}"
  local val="${CFG[$name]:-}"
  if [[ -z "$val" || "$val" == "$placeholder" ]]; then
    echo "Config: $name is still unset or a placeholder." >&2
    if [[ "$name" == "IGLOGIN_PASSCODE" ]]; then
      echo "  Set it in igate.secrets, or export IGATE_PASSCODE. See docs/use/configuration.md." >&2
    fi
    exit 1
  fi
}

# Capability values and combinations. Rejected here, at `config` and `up`, so a
# configuration that cannot key the radio fails before anything is started rather
# than on the air.
validate_capabilities() {
  case "${CFG[CAT]}" in
    hamlib|none) ;;
    *) echo "Config: CAT = '${CFG[CAT]}' is not valid. Use hamlib or none." >&2; exit 1 ;;
  esac
  case "${CFG[PTT_METHOD]}" in
    rig|cm108|rts|dtr) ;;
    *) echo "Config: PTT_METHOD = '${CFG[PTT_METHOD]}' is not valid. Use rig, cm108, rts or dtr." >&2; exit 1 ;;
  esac

  # PTT by CAT command needs a CAT connection to send it over.
  if [[ "${CFG[PTT_METHOD]}" == rig && "${CFG[CAT]}" != hamlib ]]; then
    echo "Config: PTT_METHOD = rig requires CAT = hamlib — with no CAT link there is nothing to key the radio over." >&2
    exit 1
  fi

  case "${CFG[PTT_METHOD]}" in
    # Recognized, but no start path exists: refused outright rather than
    # half-working, because the half that would work is the transmitter.
    rts|dtr)
      echo "Config: PTT_METHOD = ${CFG[PTT_METHOD]} is not supported yet; rig and cm108 are implemented." >&2
      exit 1
      ;;
    cm108)
      local gpio="${CFG[CM108_GPIO]:-3}" dev="${CFG[CM108_DEVICE]:-}"
      if [[ ! "$gpio" =~ ^[1-8]$ ]]; then
        echo "Config: CM108_GPIO = '${gpio}' is not valid. Use 1 to 8; the Digirig Lite keys on 3." >&2
        exit 1
      fi
      # Direwolf accepts only a /dev path here.
      if [[ -n "$dev" && ! "$dev" =~ ^/dev/hidraw[0-9]+$ ]]; then
        echo "Config: CM108_DEVICE = '${dev}' must be /dev/hidrawN, or blank to find it from ADEVICE." >&2
        exit 1
      fi
      if [[ -z "$dev" && -z "$(audio_card_number)" && "${CFG[ADEVICE]:-}" != auto ]]; then
        echo "Config: PTT_METHOD = cm108 finds its device from ADEVICE's card number, and ADEVICE = '${CFG[ADEVICE]}' has none." >&2
        echo "  Use a numbered ADEVICE (plughw:N,0), or set CM108_DEVICE." >&2
        exit 1
      fi
      ;;
  esac
}

validate_web() {
  case "${CFG[WEB_MONITOR]:-no}" in
    yes|no) ;;
    *) echo "Config: WEB_MONITOR = '${CFG[WEB_MONITOR]}' is not valid. Use yes or no." >&2; exit 1 ;;
  esac
  local port="${CFG[WEB_PORT]:-8080}"
  if [[ ! "$port" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
    echo "Config: WEB_PORT = '${port}' is not a port number." >&2
    exit 1
  fi
}

validate_usb_id() {
  local id="${CFG[USB_ID]:-}"
  if [[ -n "$id" && ! "$id" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]]; then
    echo "Config: USB_ID = '${id}' is not valid. Use vendor:product as lsusb prints it, e.g. 0d8c:0012." >&2
    exit 1
  fi
  if [[ "${CFG[ADEVICE]:-}" == auto && -z "$id" ]]; then
    echo "Config: ADEVICE = auto needs USB_ID (vendor:product) to find the radio's sound card." >&2
    echo "  Run lsusb with the radio plugged in, or set ADEVICE to plughw:N,0." >&2
    exit 1
  fi
}

validate_rf_quiet() {
  local m="${CFG[RF_QUIET_MINUTES]:-}"
  [[ -z "$m" ]] && return 0
  if [[ ! "$m" =~ ^[0-9]+$ ]] || (( m > 1440 )); then
    echo "Config: RF_QUIET_MINUTES = '${m}' is not valid. Use a number of minutes from 0 to 1440 (0 = never warn)." >&2
    exit 1
  fi
}

validate_device_wait() {
  local w="${CFG[DEVICE_WAIT]:-0}"
  if [[ ! "$w" =~ ^[0-9]+$ ]] || (( w > 600 )); then
    echo "Config: DEVICE_WAIT = '${w}' is not valid. Use a number of seconds from 0 to 600." >&2
    exit 1
  fi
}

validate_config() {
  if [[ -n "$LAYER_ERRORS" ]]; then
    printf '%s' "$LAYER_ERRORS" >&2
    exit 1
  fi
  require MYCALL
  require ADEVICE
  validate_capabilities
  validate_web
  validate_usb_id
  validate_rf_quiet
  validate_device_wait
  if [[ "${CFG[CAT]}" == hamlib ]]; then
    require RIG_MODEL
    require CAT_DEVICE
    require CAT_BAUD
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig ]]; then
    require PTT_DEVICE
    require PTT_TYPE
  fi
  require IGLOGIN_CALL
  require IGLOGIN_PASSCODE
  require WHITELIST_CALLS
}

# WHITELIST_CALLS is comma-separated in the config file; render as the
# slash-chained addressee filter Direwolf expects: g/KD3CCO*/W3XYZ*
# A position beacon so the station appears on aprs.fi. Deliberately optional and
# off by default: this project's premise is transmitting as little as possible.
#
# BEACON_TO = IG sends it to APRS-IS over the internet and never keys the radio,
# which is what puts the station on the map without using airtime. BEACON_TO = RF
# transmits it on 144.390 as well, which is a real cost on a shared national
# channel and should be a considered choice.
# The digipeat path applied to everything this station transmits: gated
# messages and beacons alike. Blank means direct, with no digipeater.
#
# Naming a digipeater explicitly is the deterministic choice, because a
# digipeater repeats any packet carrying its own callsign in the path whatever
# WIDEn-N aliases it answers to. The generic form depends on that digi's alias
# configuration, which has to be read off live paths rather than assumed.
#
# This comment previously asserted that W3YA-1 answers WIDE2 and not WIDE1.
# That is wrong, and igate.conf records the packet that disproves it. The
# mistake came from reading paths where W3YA-1 happened to consume a WIDE2
# hop — which only means some other digipeater reached the WIDE1 first, not
# that W3YA-1 declines one. See the TX_VIA notes in igate.conf for the
# evidence and for how to read a path.
build_tx_via() {
  local via="${CFG[TX_VIA]:-}"
  if [[ -z "$via" ]]; then
    # Legacy: IGTXVIA carried the channel and the path together ("0 WIDE2-1").
    # Keep honouring the path part of an older config file.
    local legacy="${CFG[IGTXVIA]:-}"
    legacy="${legacy#0}"
    via="$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' <<<"$legacy")"
  fi
  # Commas are the natural separator to write; this returns the path
  # space-separated so callers can normalize it, and every emit site converts
  # back to whatever that directive wants.
  #
  # BOTH directives want commas, and for the same reason: Direwolf splits a
  # config line on whitespace, so a path written with spaces is not a path with
  # several hops in it — it is one hop followed by tokens the parser never
  # looks at. `IGTXVIA 0 WIDE1-1 WIDE2-2` would silently mean `WIDE1-1`, which
  # is the worst kind of wrong here: a message goes out one hop short and every
  # log says it was transmitted. Single-element paths hid this for as long as
  # TX_VIA had one element.
  tr ',' ' ' <<<"$via" | sed -e 's/  */ /g' -e 's/^ //' -e 's/ $//'
}

# The beacon's path, which is NOT necessarily the path a gated message takes.
#
# Direwolf keeps these apart already — IGTXVIA sets the path on traffic gated
# from APRS-IS to RF, and PBEACON's own via= sets the beacon's — and this
# script used to drive both from TX_VIA, which made them one decision. They are
# not one decision, because the two have volumes that differ by two orders of
# magnitude: the beacon goes out every BEACON_EVERY, forever, while a gated
# message to a whitelisted station is a rare event. Buying reach for the rare
# event by lengthening the path costs almost nothing; paying the same price on
# every beacon is what makes long paths unpopular, and deservedly.
#
# Blank inherits TX_VIA, which is what every existing config file does and
# means nothing changes for anyone who does not set this. The literal words
# "direct" or "none" mean no path at all.
build_beacon_via() {
  local via="${CFG[BEACON_VIA]:-}"
  [[ -z "$via" ]] && { build_tx_via; return; }
  case "${via,,}" in
    direct|none) return ;;
  esac
  tr ',' ' ' <<<"$via" | sed -e 's/  */ /g' -e 's/^ //' -e 's/ $//'
}

# Maidenhead grid square -> decimal degrees, at the center of the square.
# Deliberately the preferred way to give a beacon position: a 6-character grid
# is about 4 x 6 km, so it is rounded by construction rather than by remembering
# to round. Plain awk, not gawk — no strftime here, so mawk is fine.
grid_to_latlon() {
  local g="${1^^}" n="${#1}"
  [[ "$g" =~ ^[A-R][A-R][0-9][0-9]([A-X][A-X])?$ ]] || return 1
  awk -v g="$g" -v n="$n" '
    BEGIN {
      F = index("ABCDEFGHIJKLMNOPQR", substr(g,1,1)) - 1
      S = index("ABCDEFGHIJKLMNOPQR", substr(g,2,1)) - 1
      lon = -180 + F * 20
      lat =  -90 + S * 10
      lon += substr(g,3,1) * 2
      lat += substr(g,4,1) * 1
      if (n >= 6) {
        lon += (index("ABCDEFGHIJKLMNOPQRSTUVWX", substr(g,5,1)) - 1) * (5/60)
        lat += (index("ABCDEFGHIJKLMNOPQRSTUVWX", substr(g,6,1)) - 1) * (2.5/60)
        lon += (5/60)/2; lat += (2.5/60)/2
      } else {
        lon += 1; lat += 0.5
      }
      printf "%.4f %.4f\n", lat, lon
    }'
}

build_beacon() {
  local to="${CFG[BEACON_TO]:-off}"
  local lat="${CFG[BEACON_LAT]:-}" lon="${CFG[BEACON_LON]:-}"
  local every="${CFG[BEACON_EVERY]:-30:00}"
  local comment="${CFG[BEACON_COMMENT]:-}"

  [[ "$to" == "off" || -z "$to" ]] && return 0

  # A grid square, if given, is authoritative — it is the rounded form.
  local grid="${CFG[BEACON_GRID]:-}"
  if [[ -n "$grid" ]]; then
    local derived
    if ! derived="$(grid_to_latlon "$grid")"; then
      echo "Warning: BEACON_GRID='${grid}' is not a valid Maidenhead locator (e.g. FN10cs); no beacon." >&2
      return 0
    fi
    read -r lat lon <<<"$derived"
  fi

  if [[ -z "$lat" || -z "$lon" ]]; then
    echo "Warning: BEACON_TO=${to} but no position is set (BEACON_GRID or BEACON_LAT/BEACON_LON); no beacon." >&2
    return 0
  fi

  # Overlay character on the "&" gateway symbol, which is how APRS advertises
  # what kind of gate this is:
  #   R  receive-only iGate      I  generic iGate
  #   T  transmitting iGate, 1-hop path    2  transmitting iGate, 2-hop path
  # R is the default here because it describes what this station does for
  # everybody else: the transmit path is whitelist-only, so no other operator's
  # messages are ever relayed to RF. Advertising T would invite someone to rely
  # on delivery this gate will not perform.
  local overlay="${CFG[BEACON_OVERLAY]:-R}"

  # via= applies only to the RF beacon; a digipeat path is meaningless on the
  # copy sent straight to APRS-IS over the internet. This is BEACON_VIA, not
  # TX_VIA: see build_beacon_via for why the beacon and a gated message do not
  # want the same answer.
  local bvia; bvia="$(build_beacon_via)"
  _emit_beacon() {
    printf 'PBEACON %sdelay=%s every=%s overlay=%s symbol="igate" lat=%s long=%s' \
      "$1" "$2" "$every" "$overlay" "$lat" "$lon"
    [[ -n "$comment" ]] && printf ' comment="%s"' "$comment"
    [[ -z "$1" && -n "$bvia" ]] && printf ' via="%s"' "${bvia// /,}"
    printf '\n'
  }

  case "$to" in
    IG)   _emit_beacon "sendto=IG " "0:30" ;;
    RF)   _emit_beacon "" "1:00" ;;
    # Both paths: the RF beacon is what local stations see on their radios, and
    # the IS beacon guarantees the station appears on aprs.fi even when no
    # neighboring iGate happens to hear and gate the RF one.
    BOTH) _emit_beacon "sendto=IG " "0:30"; _emit_beacon "" "1:00" ;;
    *)    echo "Warning: BEACON_TO='${to}' is not IG, RF, BOTH or off; no beacon." >&2; return 0 ;;
  esac
}

# A status report (APRS data type `>`), which is what aprs.fi shows as "Last
# status". Without one, whatever last sent a status sticks there indefinitely:
# linktest_sweep.py sends status frames on purpose, so a finished sweep leaves
# a string like "LT T030 b115 linktest.linktest..." as this station's public
# status until something replaces it. Observed on 2026-11-14, weeks after the
# sweep that put it there.
#
# PBEACON cannot do this; it builds a position report. CBEACON passes an
# information field through verbatim, and the leading ">" is what makes it a
# status rather than a comment.
#
# Destination follows BEACON_TO and the RF path follows BEACON_VIA, because a
# status is the same class of traffic as the position beacon and does not
# deserve a third set of knobs.
build_status_beacon() {
  local text="${CFG[STATUS_TEXT]:-}"
  [[ -z "$text" ]] && return 0
  local to="${CFG[BEACON_TO]:-off}"
  [[ "$to" == "off" || -z "$to" ]] && return 0
  local every="${CFG[STATUS_EVERY]:-4:00:00}"

  # The APRS status field holds 62 characters. Receiving software truncates a
  # longer one rather than rejecting it, which is worse than refusing to send
  # it, because the truncation is invisible from here.
  if (( ${#text} > 62 )); then
    echo "Warning: STATUS_TEXT is ${#text} characters and the APRS status field holds 62; no status beacon." >&2
    return 0
  fi

  local bvia; bvia="$(build_beacon_via)"
  _emit_status() {
    printf 'CBEACON %sdelay=%s every=%s info=">%s"' "$1" "$2" "$every" "$text"
    [[ -z "$1" && -n "$bvia" ]] && printf ' via="%s"' "${bvia// /,}"
    printf '\n'
  }
  # Offset from the position beacon's delay so the two do not key together on
  # startup.
  case "$to" in
    IG)   _emit_status "sendto=IG " "2:30" ;;
    RF)   _emit_status "" "3:00" ;;
    BOTH) _emit_status "sendto=IG " "2:30"; _emit_status "" "3:00" ;;
  esac
}

status_desc() {
  local text="${CFG[STATUS_TEXT]:-}"
  [[ -z "$text" ]] && { echo "off"; return 0; }
  local to="${CFG[BEACON_TO]:-off}"
  [[ "$to" == "off" || -z "$to" ]] && { echo "off (BEACON_TO is off)"; return 0; }
  echo "every ${CFG[STATUS_EVERY]:-4:00:00} as \"${text}\" (${#text}/62 chars)"
}

# Optional restriction on what gets gated UP. "FILTER 0 IG" is the RF->APRS-IS
# direction (the reverse of "FILTER IG 0"), and d/ matches packets that were
# actually repeated by the named digipeater — Direwolf checks the AX.25
# has-been-used bit, not merely the presence of the callsign in the path.
#
# This narrows the station's usefulness to the network, so it is off by default
# and belongs in a test, not in normal operation.
build_rx_filter() {
  local via="${CFG[RX_VIA]:-}"
  [[ -z "$via" ]] && return 0
  local IFS=',' call
  local -a calls=()
  for call in $via; do
    call="$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' <<<"$call")"
    [[ -n "$call" ]] && calls+=("$call")
  done
  [[ ${#calls[@]} -eq 0 ]] && return 0
  local joined; IFS=/ joined="${calls[*]}"
  echo "FILTER    0 IG d/${joined}"
}

build_filter() {
  local raw="${CFG[WHITELIST_CALLS]}"
  local call trimmed
  local -a calls=()
  IFS=',' read -ra raw_calls <<<"$raw"
  for call in "${raw_calls[@]}"; do
    trimmed="$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' <<<"$call")"
    [[ -n "$trimmed" ]] && calls+=("$trimmed")
  done
  local IFS=/
  echo "g/${calls[*]}"
}

mask_secret() {
  local val="$1" n=${#1}
  if (( n <= 2 )); then printf '%s' "***"; return; fi
  printf '***%s' "${val: -2}"
}

# A bare "0" in the config listing reads like a port number, not like "off".
via_desc() {
  local v; v="$(build_tx_via)"
  if [[ -z "$v" ]]; then echo "direct (no digipeater)"; else echo "via ${v}"; fi
}

beacon_via_desc() {
  local v; v="$(build_beacon_via)"
  if [[ -z "$v" ]]; then echo "direct (no digipeater)"; else echo "via ${v}"; fi
}

rx_via_desc() {
  local v="${CFG[RX_VIA]:-}"
  if [[ -z "$v" ]]; then
    echo "gate everything heard"
  else
    echo "ONLY gate packets digipeated by ${v}"
  fi
}

beacon_desc() {
  local to="${CFG[BEACON_TO]:-off}"
  local where=""
  if [[ -n "${CFG[BEACON_GRID]:-}" ]]; then
    local d
    if d="$(grid_to_latlon "${CFG[BEACON_GRID]}")"; then
      where=" at ${CFG[BEACON_GRID]^^} (${d% *}, ${d#* })"
    else
      where=" at INVALID GRID '${CFG[BEACON_GRID]}'"
    fi
  elif [[ -n "${CFG[BEACON_LAT]:-}" && -n "${CFG[BEACON_LON]:-}" ]]; then
    where=" at ${CFG[BEACON_LAT]}, ${CFG[BEACON_LON]}"
  fi
  case "$to" in
    off|"") echo "off" ;;
    IG)   echo "every ${CFG[BEACON_EVERY]:-30:00} to APRS-IS only (no RF)${where}, overlay ${CFG[BEACON_OVERLAY]:-R}" ;;
    RF)   echo "every ${CFG[BEACON_EVERY]:-30:00} TRANSMITTED ON RF${where}, overlay ${CFG[BEACON_OVERLAY]:-R}" ;;
    BOTH) echo "every ${CFG[BEACON_EVERY]:-30:00} TRANSMITTED ON RF and to APRS-IS${where}, overlay ${CFG[BEACON_OVERLAY]:-R}" ;;
    *)    echo "invalid BEACON_TO='${to}'" ;;
  esac
}

port_desc() {
  if [[ "${1:-0}" == "0" ]]; then echo "0 (disabled)"; else echo "$1 (LISTENING ON ALL INTERFACES)"; fi
}

radio_desc() {
  if [[ -n "$RADIO_PROFILE" ]]; then
    echo "${CFG[RADIO]} (radios/${CFG[RADIO]}.conf, selected in ${CFG_SRC[RADIO]})"
  else
    echo "none — hardware keys come from $(basename "$CONFIG_IN_USE") itself"
  fi
}

web_desc() {
  local port="${CFG[WEB_PORT]:-8080}" bind="${CFG[WEB_BIND]:-0.0.0.0}"
  if [[ "${CFG[WEB_MONITOR]:-no}" == yes ]]; then
    if [[ "$bind" == 0.0.0.0 ]]; then
      echo "yes — started by up, stopped by down; port ${port} on all interfaces"
    else
      echo "yes — started by up, stopped by down; ${bind}:${port}"
    fi
  elif [[ -f /etc/systemd/system/igate-web.service ]]; then
    echo "no — igate-web.service runs it instead"
  else
    echo "no (not started by this script)"
  fi
}

# A hardware key's value, or why it has none. A radio without CAT has no CAT port,
# and a blank in the listing would read like a setting someone forgot.
hw_value() {  # key
  case "$1" in
    RIG_MODEL|CAT_DEVICE|CAT_BAUD)
      if [[ "${CFG[CAT]}" != hamlib ]]; then echo "not used (CAT = ${CFG[CAT]})"; return; fi ;;
    PTT_DEVICE|PTT_TYPE)
      if [[ "${CFG[PTT_METHOD]}" != rig ]]; then echo "not used (PTT_METHOD = ${CFG[PTT_METHOD]})"; return; fi ;;
    USB_ID)
      # ADEVICE is rewritten from auto to a card number as soon as the lookup
      # succeeds, so the note is what says whether auto is in use.
      if [[ -z "${CFG[USB_ID]:-}" ]]; then echo "not set (ADEVICE names the card)"; return; fi
      if [[ -z "$ADEVICE_AUTO_NOTE" ]]; then echo "${CFG[USB_ID]} (not used: ADEVICE names the card)"; return; fi ;;
  esac
  echo "${CFG[$1]:-}"
}

cm108_desc() {
  cm108_resolve
  local card; card="$(audio_card_number)"
  if [[ -n "${CFG[CM108_DEVICE]:-}" ]]; then
    echo "${CM108_PATH} (set in ${CFG_SRC[CM108_DEVICE]})"
  elif [[ -z "$card" && "${CFG[ADEVICE]:-}" == auto ]]; then
    # Nothing to look under: the sound card itself has not been found yet.
    echo "found from the sound card once it is present"
  elif [[ -n "$CM108_PATH" ]]; then
    echo "${CM108_PATH} (found on the USB device of ALSA card ${card})"
  else
    echo "none found on the USB device of ALSA card ${card} — up refuses to start without it"
  fi
}

local_desc() {
  if [[ -n "$LOCAL_CONFIG_IN_USE" ]]; then
    echo "igate.local.conf (settings for this machine)"
  else
    echo "none"
  fi
}

# Which layer supplied every setting, and every override — so "why does this
# have that value" is answered by `config` rather than by reading five files.
print_layers() {
  local key label keys
  local -A by_src=()
  for key in "${!CFG_SRC[@]}"; do
    by_src["${CFG_SRC[$key]}"]+="$key "
  done
  _sorted() { tr ' ' '\n' | sed '/^$/d' | sort | tr '\n' ' '; }

  echo "Where settings came from, lowest priority first:"
  for label in "${RADIO_PROFILE:+radios/${CFG[RADIO]}.conf}" "$(basename "$CONFIG_IN_USE")" \
               igate.local.conf igate.secrets \
               "IGATE_MODE environment variable" "IGATE_PASSCODE environment variable" \
               "built-in default"; do
    [[ -z "$label" ]] && continue
    keys="${by_src[$label]:-}"
    case "$label" in
      radios/*|"$(basename "$CONFIG_IN_USE")")
        printf '  %-36s %s keys\n' "$label" "$(wc -w <<<"$keys" | tr -d ' ')" ;;
      igate.local.conf)
        if [[ -z "$LOCAL_CONFIG_IN_USE" ]]; then
          printf '  %-36s %s\n' "$label" "(not present)"
        else
          printf '  %-36s %s\n' "$label" "$(_sorted <<<"$keys")"
        fi ;;
      *)
        [[ -n "$keys" ]] && printf '  %-36s %s\n' "$label" "$(_sorted <<<"$keys")" ;;
    esac
  done

  echo "Overrides in effect:"
  if (( ${#CFG_OVERRIDDEN[@]} == 0 )); then
    echo "  none"
  else
    for key in $(printf '%s\n' "${!CFG_OVERRIDDEN[@]}" | sort); do
      printf '  %-20s %s\n' "$key" "${CFG_OVERRIDDEN[$key]}"
    done
  fi

  if [[ -n "$LAYER_WARNINGS" ]]; then
    echo "Warnings:"
    printf '%s' "$LAYER_WARNINGS" | sed 's/^/  /'
  fi
}

print_config() {
  local filter cm108_lines="" device_wait_line=""
  filter="$(build_filter)"
  # Listed only when set, for the same reason as the CM108 lines.
  local rf_quiet_line=""
  if [[ "$(rf_quiet_minutes)" == 0 ]]; then
    rf_quiet_line=$'\n'"RF_QUIET_MINUTES = 0 (the watchdog never warns about RF silence)"
  else
    rf_quiet_line=$'\n'"RF_QUIET_MINUTES = $(rf_quiet_minutes) (watchdog says so after this long with nothing decoded)"
  fi
  if [[ -n "${CFG[DEVICE_WAIT]:-}" ]]; then
    device_wait_line=$'\n'"DEVICE_WAIT      = ${CFG[DEVICE_WAIT]}s (up waits this long for the radio's devices)"
  fi
  # Appended to the PTT_TYPE line rather than given lines of their own, so a
  # radio that does not use CM108 gets the listing it always had, blank lines
  # included.
  if [[ "${CFG[PTT_METHOD]}" == cm108 ]]; then
    cm108_lines=$'\n'"CM108_DEVICE     = $(cm108_desc)"$'\n'"CM108_GPIO       = ${CFG[CM108_GPIO]:-3}"
  fi
  cat <<EOF
DEPLOY_MODE      = ${MODE}
LOCAL_CONFIG     = $(local_desc)
RADIO            = $(radio_desc)
CAT              = ${CFG[CAT]}
PTT_METHOD       = ${CFG[PTT_METHOD]}
MYCALL           = ${CFG[MYCALL]}
MODEM            = ${CFG[MODEM]}
AUDIO_RATE       = ${CFG[AUDIO_RATE]:-48000} Hz$([[ "${CFG[AUDIO_RATE]:-48000}" == 48000 ]] && echo " (40 samples/symbol at 1200 baud)" || echo " (NOT 48000 - non-integer samples/symbol)")
ACHANNELS        = ${CFG[ACHANNELS]}
ADEVICE          = $(adevice_desc)
USB_ID           = $(hw_value USB_ID)
RIG_MODEL        = $(hw_value RIG_MODEL)
CAT_DEVICE       = $(hw_value CAT_DEVICE)
CAT_BAUD         = $(hw_value CAT_BAUD)
PTT_DEVICE       = $(hw_value PTT_DEVICE)
PTT_TYPE         = $(hw_value PTT_TYPE)${cm108_lines}
IGSERVER         = ${CFG[IGSERVER]}
IGLOGIN_CALL     = ${CFG[IGLOGIN_CALL]}
IGLOGIN_PASSCODE = $(mask_secret "${CFG[IGLOGIN_PASSCODE]}")
WHITELIST_CALLS  = ${CFG[WHITELIST_CALLS]}
TX_VIA           = $(via_desc)
BEACON_VIA       = $(beacon_via_desc)
RX_VIA           = $(rx_via_desc)
BEACON           = $(beacon_desc)
STATUS           = $(status_desc)
AGW_PORT         = $(port_desc "${CFG[AGW_PORT]:-0}")
KISS_PORT        = $(port_desc "${CFG[KISS_PORT]:-0}")
WEB_MONITOR      = $(web_desc)
IGTXLIMIT        = ${CFG[IGTXLIMIT]:-6 10}
LOG_DIR          = $(logdir_desc)${rf_quiet_line}${device_wait_line}

Resolved Direwolf FILTER: IG 0 ${filter}

$(print_layers)
EOF
}

# Direwolf's own dated packet log: one CSV per UTC day, `YYYY-MM-DD.log`, with
# an ISO timestamp column and the fields already parsed out.
#
# Passed as the documented command-line flag `-l`, NOT as a `LOGDIR` line in
# the config file. **Direwolf 1.7 ignores unknown config keywords silently** --
# verified on this station 2026-10-30 by feeding it `NOTAREALSETTING 42`, which
# drew no complaint of any kind. A directive the parser may be discarding is
# indistinguishable from one it honors until the day the data is wanted, and
# that day is the one day it cannot be recovered. `direwolf -h` documents
# `-l logdir   Directory name for log files.`
#
# This is the only timestamped record the station keeps. The console log in
# `run/` has no per-line clock, which on 2026-10-30 meant the measurement
# window had to be inferred from OTHER stations' `DDHHMMz` fields -- and those
# put phantom packets on 10-01 and 10-31 from stations whose clocks are wrong.
#
# `heard` is its own column: the station actually copied, which is the last
# USED digipeater or the source itself on a direct copy. `heard == source` is
# therefore the direct test, computed by Direwolf. Doing that by hand against
# the console log is how a too-strict pattern reported 6 stations directly
# heard on 10-30 where the right one reported 22.
#
# **This writes to the card**, unlike everything in `run/`. That is a
# departure from the image's durability design and a deliberate one: the
# writers that design removes are the continuous small random ones -- the
# journal, a swap file -- and this is a once-per-packet append of a few
# hundred bytes, on the order of a megabyte a day. `igate-archive.sh` prunes
# it. Set LOG_DIR empty to turn it off.
# How `config` reports it. Resolved the same way as the flag, so what the
# report prints is the directory direwolf is actually handed.
logdir_desc() {
  local d="${CFG[LOG_DIR]:-}"
  if [[ -z "$d" ]]; then
    printf 'off (no dated packet log)'
    return 0
  fi
  d="${d/#\~/$HOME}"
  [[ "$d" != /* ]] && d="${SCRIPT_DIR}/${d}"
  printf '%s (one CSV per UTC day, written to the card)' "$d"
}

build_logdir_flag() {   # -> "-l /path" or nothing, for the command line
  local d="${CFG[LOG_DIR]:-}"
  [[ -z "$d" ]] && return 0
  d="${d/#\~/$HOME}"
  # Relative is resolved against the install directory. See igate.conf: an
  # absolute /home/... path is readable by this script and invisible to
  # igate-web.service, which runs from /opt under ProtectHome=yes.
  [[ "$d" != /* ]] && d="${SCRIPT_DIR}/${d}"
  mkdir -p "$d" 2>/dev/null || true
  printf -- '-l\n%s\n' "$d"
}

# Direwolf's PTT line for PTT_METHOD. rts and dtr are refused by
# validate_capabilities until their start paths exist.
build_ptt_directive() {
  case "${CFG[PTT_METHOD]:-rig}" in
    rig)
      cat <<'PTT'
# rigctld bridges the radio's separate CAT and PTT serial ports; Direwolf
# just talks to it over loopback. See docs/build/deployment-modes.md, "Local control ports".
PTT RIG 2 localhost:4532
PTT
      ;;
    cm108)
      cm108_resolve
      cat <<PTT
# PTT on a GPIO pin of the USB sound card's CM108 chip, through its hidraw node.
# The node is found on the host, on the same USB device as ADEVICE, and written
# out explicitly: Direwolf's own search needs the udev database, which the
# container does not have, and could pick a different C-Media device.
PTT CM108 ${CFG[CM108_GPIO]:-3} ${CM108_PATH}
PTT
      ;;
  esac
}

render_conf() {
  local filter
  filter="$(build_filter)"
  mkdir -p "$RUN_DIR"
  cat > "$RENDERED_CONF" <<EOF
# Generated by deploy_igate.sh from igate.conf — do not edit by hand.
ACHANNELS ${CFG[ACHANNELS]}
ADEVICE   ${CFG[ADEVICE]}

CHANNEL 0
MYCALL   ${CFG[MYCALL]}
MODEM    ${CFG[MODEM]}

# Direwolf's default is 44100, which at 1200 baud is 36.75 samples per symbol,
# a non-integer, so every symbol boundary quantises to a different sample.
# 48000 gives exactly 40. It is also the native rate of the C-Media codecs in
# both the Digirig and the FTX-1, so ADEVICE's "plughw" prefix stops
# resampling the transmit audio on the way out.
#
# Measured 2026-11-26: this does NOT fix the W3YA-1 frame-length problem.
# A 32-frame sweep at 48000 matched 44100 exactly, 0/8 at both 89 and 95
# bytes and 6/8 at the 76 B control. It is set because it is correct, not
# because it changed anything.
ARATE    ${CFG[AUDIO_RATE]:-48000}

$(build_ptt_directive)

# Direwolf listens for AGW and KISS TCP clients and binds them to 0.0.0.0, with
# no authentication of any kind — anything that can reach the KISS port can
# transmit arbitrary packets under MYCALL. Docker mode concealed this by
# publishing no ports; bare-metal mode does not, so both are disabled unless
# deliberately enabled in igate.conf. Direwolf has no bind-address option, so
# "off" is the only way to make them unreachable.
AGWPORT   ${CFG[AGW_PORT]:-0}
KISSPORT  ${CFG[KISS_PORT]:-0}

IGSERVER ${CFG[IGSERVER]}
IGLOGIN  ${CFG[IGLOGIN_CALL]} ${CFG[IGLOGIN_PASSCODE]}

# Server-side subscription filter: without this, APRS-IS falls back to
# sending only traffic involving stations we've heard on RF recently — which
# is empty until this iGate has decoded something. IGFILTER asks the server
# to forward matching traffic regardless of RF-heard history.
IGFILTER  ${filter}

FILTER    IG 0 ${filter}
$(build_rx_filter)

# Direwolf's "Message Sender Position" feature transmits a position report
# from a message's sender "regardless of any other filtering rules" (see
# Successful-APRS-IGate-Operation.pdf) — a documented bypass of FILTER IG,
# observed live: the SMS gateway's own beacon was transmitted after we gated
# its messages. IGMSP 0 disables it; this project's whitelist has no
# exceptions, courtesy or otherwise.
IGMSP     0

IGTXVIA   0 $(build_tx_via | tr ' ' ',')
IGTXLIMIT ${CFG[IGTXLIMIT]:-6 10}

$(build_beacon)
$(build_status_beacon)
EOF
  chmod 600 "$RENDERED_CONF"
  echo "Wrote ${RENDERED_CONF} (whitelist filter: ${filter})"
}

render_status_html() {
  local running="$1" detail="$2" filter now status_label status_class
  filter="$(build_filter)"
  now="$(date '+%Y-%m-%d %H:%M:%S %Z')"

  local -a raw_calls=()
  IFS=',' read -ra raw_calls <<<"${CFG[WHITELIST_CALLS]:-}"
  local call trimmed calls_html=""
  for call in "${raw_calls[@]}"; do
    trimmed="$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' <<<"$call")"
    [[ -n "$trimmed" ]] && calls_html="${calls_html}<li><code>${trimmed}</code></li>"
  done

  if [[ "$running" == "true" ]]; then
    status_label="RUNNING"; status_class="up"
  else
    status_label="STOPPED"; status_class="down"
  fi

  mkdir -p "$RUN_DIR"
  cat > "$STATUS_HTML" <<EOF
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>${CFG[MYCALL]:-iGate} Status</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: -apple-system, system-ui, sans-serif; max-width: 640px; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; background: #fafafa; }
  h1 { font-size: 1.4rem; }
  h2 { font-size: 1.1rem; margin-top: 1.5rem; }
  .badge { display: inline-block; padding: .25rem .75rem; border-radius: .5rem; font-weight: 600; font-size: .85rem; vertical-align: middle; }
  .up { background: #d4f4dd; color: #146c2e; }
  .down { background: #f4d4d4; color: #8a1f1f; }
  table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
  td { padding: .35rem .5rem; border-bottom: 1px solid #e2e2e2; font-size: .95rem; }
  td:first-child { color: #666; width: 40%; }
  code { background: #eee; padding: .1rem .35rem; border-radius: .25rem; }
  ul { margin: .5rem 0; padding-left: 1.25rem; }
  .stamp { color: #888; font-size: .8rem; margin-top: 2rem; }
  @media (prefers-color-scheme: dark) {
    body { background: #181818; color: #e4e4e4; }
    td { border-color: #333; }
    td:first-child { color: #999; }
    code { background: #2a2a2a; }
    .up { background: #143d24; color: #6fe3a0; }
    .down { background: #3d1414; color: #e36f6f; }
    .stamp { color: #777; }
  }
</style>
</head>
<body>
<h1>${CFG[MYCALL]:-?} <span class="badge ${status_class}">${status_label}</span></h1>
<p>${detail}</p>

<table>
<tr><td>Mode</td><td>${MODE}</td></tr>
<tr><td>APRS-IS server</td><td>${CFG[IGSERVER]:-}</td></tr>
<tr><td>Login call</td><td>${CFG[IGLOGIN_CALL]:-}</td></tr>
<tr><td>Audio device</td><td><code>${CFG[ADEVICE]:-}</code></td></tr>
<tr><td>CAT device</td><td><code>$(hw_value CAT_DEVICE)</code></td></tr>
<tr><td>PTT device</td><td><code>$(if [[ "${CFG[PTT_METHOD]}" == cm108 ]]; then cm108_desc; else hw_value PTT_DEVICE; fi)</code></td></tr>
<tr><td>TX via</td><td>$(via_desc)</td></tr>
<tr><td>Beacon via</td><td>$(beacon_via_desc)</td></tr>
<tr><td>RX gating</td><td>$(rx_via_desc)</td></tr>
<tr><td>TX rate limit</td><td>${CFG[IGTXLIMIT]:-}</td></tr>
<tr><td>Direwolf FILTER</td><td><code>IG 0 ${filter}</code></td></tr>
</table>

<h2>Whitelisted calls</h2>
<ul>${calls_html}</ul>

<p class="stamp">Static snapshot generated ${now} by <code>./deploy_igate.sh status</code>.
This page does not auto-update — re-run <code>status</code> (or <code>restart</code>
after editing <code>igate.conf</code>) to refresh it.</p>
</body>
</html>
EOF
}

require_docker() {
  command -v docker >/dev/null || {
    echo "docker not found on PATH. Install Docker, or see docs/design/design-and-prototype.md for the Podman equivalent." >&2
    exit 1
  }
}

image_exists() {
  docker image inspect "$IMAGE_NAME" >/dev/null 2>&1
}

# What this checkout's image must contain. An image built from an older
# Dockerfile or entrypoint.sh is rebuilt rather than reused: the entrypoint
# decides whether rigctld starts, and one that predates CAT = none would refuse
# to run a radio without CAT, or start rigctld against a port that is not there.
image_context_hash() {
  cat "${SCRIPT_DIR}/Dockerfile" "${SCRIPT_DIR}/entrypoint.sh" | sha256sum | cut -c1-16
}

image_current() {
  local label
  label="$(docker image inspect -f '{{index .Config.Labels "igate.context"}}' "$IMAGE_NAME" 2>/dev/null || true)"
  [[ -n "$label" && "$label" == "$(image_context_hash)" ]]
}

is_running() {
  [[ -n "$(docker ps -q --filter "name=^/${CONTAINER_NAME}$")" ]]
}

container_exists() {
  [[ -n "$(docker ps -aq --filter "name=^/${CONTAINER_NAME}$")" ]]
}

gid_of() {
  getent group "$1" 2>/dev/null | cut -d: -f3
}

# Refuse to start if the ALSA card named by ADEVICE isn't present. Learned the
# hard way: PTT rides the serial port while audio rides the USB codec, so if
# the codec is gone (unplugged, re-enumerated) Direwolf still keys the radio
# and transmits an unmodulated carrier — audible, but nothing can decode it.
# --- finding the radio's sound card by what it is, not where it is ---
# USB_ID (vvvv:pppp) names the radio's USB device. With ADEVICE = auto the card
# number is looked up at every start, and again on each poll while `up` waits, so
# the radio can be plugged into any port, or turn up late, without editing config.
ADEVICE_AUTO_NOTE=""

# ALSA card numbers whose USB device matches USB_ID, one per line.
radio_usb_cards() {
  local id="${CFG[USB_ID]:-}" c dev usb v p
  [[ -n "$id" ]] || return 0
  id="${id,,}"
  for c in "${SYSFS_ROOT}"/class/sound/card*; do
    [[ -e "$c/device" ]] || continue
    dev="$(readlink -f "$c/device" 2>/dev/null)" || continue
    # A USB card's device is one interface of the USB device; the ids live on the
    # device itself, one level up.
    usb="$dev"
    [[ -r "$usb/idVendor" ]] || usb="${dev%/*}"
    [[ -r "$usb/idVendor" && -r "$usb/idProduct" ]] || continue
    v="$(cat "$usb/idVendor" 2>/dev/null)"; p="$(cat "$usb/idProduct" 2>/dev/null)"
    [[ "${v,,}:${p,,}" == "$id" ]] && printf '%s\n' "${c##*/card}"
  done
  return 0
}

# Turns ADEVICE = auto into plughw:N,0 when exactly one card matches. Two matching
# cards are left unresolved on purpose: picking one could key the wrong radio.
resolve_auto_adevice() {
  [[ "${CFG[ADEVICE]:-}" == auto ]] || return 0
  local -a cards=()
  mapfile -t cards < <(radio_usb_cards)
  if (( ${#cards[@]} == 1 )); then
    CFG[ADEVICE]="plughw:${cards[0]},0"
    ADEVICE_AUTO_NOTE="found by USB_ID ${CFG[USB_ID]} on ALSA card ${cards[0]}"
  elif (( ${#cards[@]} > 1 )); then
    ADEVICE_AUTO_NOTE="USB_ID ${CFG[USB_ID]} matches ALSA cards ${cards[*]} — set ADEVICE to say which"
  else
    ADEVICE_AUTO_NOTE="no sound card with USB_ID ${CFG[USB_ID]:-unset} is present"
  fi
  return 0
}

adevice_desc() {
  if [[ -n "$ADEVICE_AUTO_NOTE" ]]; then
    echo "${CFG[ADEVICE]} (${ADEVICE_AUTO_NOTE})"
  else
    echo "${CFG[ADEVICE]:-}"
  fi
}

# Card number out of ADEVICE. Handles plughw:N,M / hw:N,M / plughw:N.
# Empty for non-numeric card names.
audio_card_number() {
  if [[ "${CFG[ADEVICE]:-}" =~ ^[a-z]*hw:([0-9]+) ]]; then
    printf '%s\n' "${BASH_REMATCH[1]}"
  fi
  return 0
}

require_audio_device() {
  # Last chance to resolve: `up` reaches here directly when DEVICE_WAIT is 0.
  resolve_auto_adevice
  local adev="${CFG[ADEVICE]:-}" card
  if [[ "$adev" == auto ]]; then
    echo "ERROR: ADEVICE = auto, but ${ADEVICE_AUTO_NOTE}." >&2
    echo "  Sound cards present:" >&2
    cat /proc/asound/cards 2>/dev/null | sed 's/^/    /' >&2
    echo "  Check the radio is plugged in, or set ADEVICE in igate.local.conf." >&2
    echo "  Refusing to start: PTT would still key the radio, transmitting a carrier with no audio." >&2
    exit 1
  fi
  card="$(audio_card_number)"
  if [[ -z "$card" ]]; then
    echo "Note: cannot parse a card number from ADEVICE='${adev}'; skipping audio device check." >&2
    return 0
  fi
  if [[ ! -e "/dev/snd/controlC${card}" ]]; then
    echo "ERROR: ADEVICE='${adev}' refers to ALSA card ${card}, but /dev/snd/controlC${card} does not exist." >&2
    echo "  The radio's USB audio codec is not connected (or re-enumerated to a different card)." >&2
    echo "  Refusing to start: PTT would still key the radio, transmitting a carrier with no audio." >&2
    echo "  Check the USB cable, then run 'arecord -l'. If this machine numbers the card differently," >&2
    echo "  set ADEVICE in igate.local.conf (see igate.local.conf.example)." >&2
    exit 1
  fi
}

# --- CM108 PTT: a GPIO pin on the USB sound card (Digirig Lite and similar) ---
# Where the sound card and its hidraw node are looked up. Tests point it at a
# fake sysfs tree; nothing in normal operation sets it.
SYSFS_ROOT="${IGATE_SYSFS_ROOT:-/sys}"
CM108_PATH=""
CM108_GID=""

# The hidraw node on the same USB device as ALSA card N, if any.
#
# Derived from the audio card rather than taken as the first C-Media device
# present, because PTT must key the interface whose audio Direwolf is using. A
# machine with two USB sound cards — and the FTX-1's built-in codec is itself a
# C-Media chip — would otherwise key whichever enumerated first.
cm108_hidraw_for_card() {  # card-number
  local card="$1" snd usb h hd
  [[ -n "$card" ]] || return 0
  snd="$(readlink -f "${SYSFS_ROOT}/class/sound/card${card}/device" 2>/dev/null || true)"
  # A USB audio card's device is an interface such as .../1-2/1-2:1.0. Anything
  # else (a PCI card, say) has no GPIO device to find, and its parent directory
  # would match unrelated hidraw nodes.
  [[ "${snd##*/}" =~ ^[0-9]+-[0-9.]+:[0-9]+\.[0-9]+$ ]] || return 0
  usb="${snd%/*}"
  for h in "${SYSFS_ROOT}"/class/hidraw/hidraw*; do
    [[ -e "$h" ]] || continue
    hd="$(readlink -f "$h/device" 2>/dev/null || true)"
    # One of this USB device's own interfaces: ".../1-2/1-2:1.3/...". A device on
    # a hub port below it (".../1-2/1-2.1/...") is a different device.
    if [[ "$hd" == "${usb}/${usb##*/}:"* ]]; then
      echo "/dev/${h##*/}"
    fi
  done
  return 0
}

# Sets CM108_PATH: CM108_DEVICE if set, otherwise found from ADEVICE's card.
cm108_resolve() {
  CM108_PATH="${CFG[CM108_DEVICE]:-}"
  if [[ -z "$CM108_PATH" ]]; then
    CM108_PATH="$(cm108_hidraw_for_card "$(audio_card_number)" | head -n 1)"
  fi
}

# Device-node checks, as functions so tests can stand in for nodes that do not
# exist on the test machine.
_dev_exists() { [[ -e "$1" ]]; }
_dev_mode_gid() { stat -Lc '%a %g' "$1" 2>/dev/null; }
_dev_user_rw() { [[ -r "$1" && -w "$1" ]]; }

cm108_udev_help() {
  echo "  The udev rule in this project gives the audio group that access:" >&2
  echo "    sudo cp ${SCRIPT_DIR}/udev/99-igate-cm108.rules /etc/udev/rules.d/" >&2
  echo "    sudo udevadm control --reload-rules" >&2
  echo "  then unplug and replug the interface, and check with: ls -l /dev/hidraw*" >&2
  echo "  (Installing the direwolf package installs the same rule as 99-direwolf-cmedia.rules.)" >&2
}

# --- waiting for the radio's devices ---
# A USB radio can appear after `up` runs. At boot the gateway service can start
# while a hub is still retrying a port (seen with a Digirig Lite behind a powered
# hub), and a radio switched on later appears later still. DEVICE_WAIT, in
# seconds, lets `up` wait for the devices instead of refusing at once. Unset or 0
# means no wait, which suits an interactive `up`; the Pi image sets 60.

# Prints what is not there yet, space-separated; nothing when all is present.
# A CM108 node counts as missing until udev has given it its group, since the
# node appears a moment before the rule is applied to it.
# Callers read this through $(...), which is a subshell: anything it resolves is
# lost on return. Callers that act on the answer call resolve_auto_adevice first,
# in their own shell, and this only reports.
radio_devices_missing() {
  local card missing="" mg mode gid
  if [[ "${CFG[ADEVICE]:-}" == auto ]]; then
    printf '%s' "radio-sound-card(USB_ID ${CFG[USB_ID]:-unset})"
    return 0
  fi
  card="$(audio_card_number)"
  if [[ -n "$card" && ! -e "/dev/snd/controlC${card}" ]]; then
    missing+="ALSA-card-${card} "
  fi
  if [[ "${CFG[PTT_METHOD]}" == cm108 ]]; then
    # A node found through the card cannot exist while the card does not, so the
    # sysfs lookup is skipped — this runs every second while the radio is absent.
    if [[ -z "${CFG[CM108_DEVICE]:-}" && -n "$card" && ! -e "/dev/snd/controlC${card}" ]]; then
      missing+="CM108-PTT-device "
    elif cm108_resolve; [[ -z "$CM108_PATH" ]] || ! _dev_exists "$CM108_PATH"; then
      missing+="CM108-PTT-device "
    else
      mg="$(_dev_mode_gid "$CM108_PATH")"; mode="${mg% *}"; gid="${mg#* }"
      if [[ ! "$mode" =~ ^[0-7]+$ ]] || (( (8#$mode & 8#060) != 8#060 )) || [[ "$gid" == 0 ]]; then
        missing+="${CM108_PATH}-permissions "
      fi
    fi
  fi
  if [[ "${CFG[CAT]}" == hamlib && ! -e "${CFG[CAT_DEVICE]:-}" ]]; then
    missing+="${CFG[CAT_DEVICE]:-CAT_DEVICE} "
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig && ! -e "${CFG[PTT_DEVICE]:-}" ]]; then
    missing+="${CFG[PTT_DEVICE]:-PTT_DEVICE} "
  fi
  printf '%s' "${missing% }"
}

# Returns once everything is present or the time is up. It never refuses by
# itself: the checks that follow in `up` do that, with their specific messages.
wait_for_radio_devices() {
  local limit="${CFG[DEVICE_WAIT]:-0}" missing waited=0
  (( limit > 0 )) || return 0
  # The radio may still be enumerating, so the card lookup is redone on every
  # poll, not only at the start: a device that appears mid-wait is picked up on
  # whatever card number it lands on.
  resolve_auto_adevice
  missing="$(radio_devices_missing)"
  [[ -n "$missing" ]] || return 0
  echo "Waiting up to ${limit}s for the radio's devices: ${missing}"
  while (( waited < limit )); do
    sleep 1
    waited=$((waited + 1))
    resolve_auto_adevice
    missing="$(radio_devices_missing)"
    if [[ -z "$missing" ]]; then
      echo "Radio devices present after ${waited}s."
      return 0
    fi
  done
  echo "Still missing after ${limit}s: ${missing}" >&2
  return 0
}

# Refuse to start without a usable PTT device, for the same reason as a missing
# audio card: the gateway would come up looking healthy and every transmission
# would fail. Sets CM108_PATH and CM108_GID.
require_cm108_device() {
  local card found mg mode gid group
  card="$(audio_card_number)"
  cm108_resolve
  if [[ -z "$CM108_PATH" ]]; then
    echo "ERROR: PTT_METHOD = cm108, but the USB device of ALSA card ${card} (ADEVICE='${CFG[ADEVICE]}') has no hidraw node." >&2
    echo "  Check the interface is plugged in and that ADEVICE is its card ('arecord -l')." >&2
    echo "  Refusing to start: with no PTT device nothing can be transmitted." >&2
    exit 1
  fi
  if ! _dev_exists "$CM108_PATH"; then
    echo "ERROR: CM108_DEVICE = '${CM108_PATH}' does not exist. Refusing to start." >&2
    exit 1
  fi

  if [[ -n "${CFG[CM108_DEVICE]:-}" ]]; then
    found="$(cm108_hidraw_for_card "$card" | head -n 1)"
    if [[ -n "$found" && "$found" != "$CM108_PATH" ]]; then
      echo "Warning: CM108_DEVICE is ${CM108_PATH}, but ALSA card ${card}'s own GPIO device is ${found}." >&2
      echo "  PTT and audio are on different interfaces; leave CM108_DEVICE blank unless that is intended." >&2
    fi
  fi

  mg="$(_dev_mode_gid "$CM108_PATH")"
  mode="${mg% *}"; gid="${mg#* }"
  # By default hidraw nodes are root:root 0600. Group read-write for a group
  # other than root is what the udev rule provides, and what lets the container
  # reach the node through --group-add.
  if [[ ! "$mode" =~ ^[0-7]+$ ]] || (( (8#$mode & 8#060) != 8#060 )) || [[ "$gid" == 0 ]]; then
    echo "ERROR: ${CM108_PATH} is not readable and writable by a non-root group (mode ${mode:-?}, gid ${gid:-?})," >&2
    echo "  so PTT could not key the radio. Refusing to start." >&2
    cm108_udev_help
    exit 1
  fi
  # Bare-metal runs Direwolf as this user, so this user needs the access itself.
  if [[ "$MODE" == bare-metal ]] && ! _dev_user_rw "$CM108_PATH"; then
    group="$(getent group "$gid" | cut -d: -f1)"
    echo "ERROR: ${CM108_PATH} belongs to group '${group:-$gid}', and this user is not in it. Refusing to start." >&2
    echo "  sudo usermod -aG ${group:-$gid} \$USER   then log out and back in." >&2
    exit 1
  fi
  CM108_GID="$gid"
}

# Apply the calibrated ALSA mixer levels. These reset to device defaults every
# time the radio's USB re-enumerates, and the defaults are wrong: the default
# TX level over-deviates (signal is audible but nothing can decode it) and the
# default capture gain is far too low to decode anything. Getting this wrong
# fails silently, so `up` always sets it rather than trusting what survived.
apply_audio_levels() {
  local card tx rx agc
  card="$(audio_card_number)"
  [[ -z "$card" ]] && return 0
  command -v amixer >/dev/null || {
    echo "Note: amixer not found; skipping audio level setup (install alsa-utils)." >&2
    return 0
  }

  tx="${CFG[TX_AUDIO_LEVEL]:-}"
  rx="${CFG[RX_AUDIO_LEVEL]:-}"
  agc="${CFG[DISABLE_AGC]:-yes}"

  # Control names differ between codecs, and a wrong name does nothing but print
  # a Note — so they are profile settings, defaulting to the FTX-1's codec. Run
  # `./deploy_igate.sh audio` to see the names a given interface really has.
  local tx_ctl="${CFG[MIXER_TX_CONTROL]:-Speaker Playback Volume}"
  local rx_ctl="${CFG[MIXER_RX_CONTROL]:-Mic Capture Volume}"
  local agc_ctl="${CFG[MIXER_AGC_CONTROL]:-Auto Gain Control}"

  if [[ -n "$tx" ]]; then
    amixer -c "$card" cset name="${tx_ctl}" "${tx},${tx}" >/dev/null 2>&1 \
      && echo "Audio: TX level ${tx}" \
      || echo "Note: could not set TX level (no '${tx_ctl}' on card ${card})." >&2
  fi
  if [[ -n "$rx" ]]; then
    amixer -c "$card" cset name="${rx_ctl}" "${rx},${rx}" >/dev/null 2>&1 \
      && echo "Audio: RX level ${rx}" \
      || echo "Note: could not set RX level (no '${rx_ctl}' on card ${card})." >&2
  fi
  if [[ "$agc" == "yes" ]]; then
    amixer -c "$card" cset name="${agc_ctl}" off >/dev/null 2>&1 \
      && echo "Audio: AGC off"
  fi
}



# Put the radio on the right frequency and mode via CAT, after rigctld is up.
#
# This exists because a mode slip is silent and catastrophic: in plain FM the
# FTX-1 modulates from the MIC input rather than the USB codec, so Direwolf
# keys the radio and transmits a clean carrier with no data in it. Everything
# looks correct — PTT works, the waterfall shows a signal — but nothing on
# earth can decode it. PKTFM is hamlib's name for the radio's FM-D mode.
apply_radio_settings() {
  # Nothing to set it with, and nothing to read it back from. The operator is the
  # only check that the radio is on the right frequency, so say so on every start.
  if [[ "${CFG[CAT]:-hamlib}" != hamlib ]]; then
    echo "Radio: no CAT control (CAT = ${CFG[CAT]}). Frequency is whatever the radio is set to — it must be 144.390 MHz FM."
    return 0
  fi
  [[ "${CFG[RADIO_SET_ON_UP]:-yes}" == "yes" ]] || return 0
  local freq="${CFG[RADIO_FREQ]:-}" mode="${CFG[RADIO_MODE]:-PKTFM}"
  local pb="${CFG[RADIO_PASSBAND]:-16000}"
  [[ -z "$freq" ]] && return 0

  local rc=(rigctl -m 2 -r 127.0.0.1:4532)
  [[ "$MODE" == docker ]] && rc=(docker exec "$CONTAINER_NAME" rigctl -m 2 -r 127.0.0.1:4532)

  # rigctld needs a moment after container start before it answers.
  local i
  for i in $(seq 1 10); do
    timeout 5 "${rc[@]}" f >/dev/null 2>&1 && break
    sleep 1
  done

  if timeout 5 "${rc[@]}" F "$freq" >/dev/null 2>&1 \
     && timeout 5 "${rc[@]}" M "$mode" "$pb" >/dev/null 2>&1; then
    # rigctl against a network rig prints rigctld's version banner before the
    # answer, so the banner has to be filtered out. Taking the first line
    # captured the banner instead of the value, which made this log line
    # meaningless and — far worse — silently disabled the plain-FM check below,
    # since the banner never equals "FM".
    local got_f got_m
    got_f="$(timeout 5 "${rc[@]}" f 2>/dev/null | grep -v '^rigctld:' | head -1)"
    got_m="$(timeout 5 "${rc[@]}" m 2>/dev/null | grep -v '^rigctld:' | head -1)"
    echo "Radio: ${got_f} Hz, mode ${got_m}"
    if [[ "$got_m" == "FM" ]]; then
      echo "  WARNING: radio reports plain FM, not data-FM. Transmit audio comes" >&2
      echo "  from the mic instead of USB — transmissions will NOT decode." >&2
    fi
  else
    echo "Note: could not set radio frequency/mode via CAT (is rigctld up?)." >&2
  fi
}


# --- egress restriction ------------------------------------------------------
# The container needs exactly two things off-box: DNS, and a TCP connection to
# the APRS-IS server. Docker's default bridge grants unrestricted outbound
# access, so the container is placed on its own network and filtered in the
# DOCKER-USER chain, which Docker consults before its own forwarding rules.
#
# Requires root (iptables). Set RESTRICT_EGRESS = no to skip.
egress_enabled() { [[ "${CFG[RESTRICT_EGRESS]:-yes}" == "yes" ]]; }

network_ensure() {
  docker network inspect "$NETWORK_NAME" >/dev/null 2>&1 && return 0
  docker network create --subnet "$NETWORK_SUBNET" "$NETWORK_NAME" >/dev/null \
    && echo "Created network ${NETWORK_NAME} (${NETWORK_SUBNET})"
}

egress_rules_present() {
  sudo -n iptables -C DOCKER-USER -s "$NETWORK_SUBNET" -j DROP 2>/dev/null
}

egress_apply() {
  egress_enabled || return 0
  command -v iptables >/dev/null || { echo "Note: iptables not found; egress unrestricted." >&2; return 0; }

  local port="${CFG[IGSERVER_PORT]:-14580}"
  if ! sudo -n true 2>/dev/null; then
    echo "Note: egress restriction needs sudo. Run 'sudo -v' then 'up' again," >&2
    echo "      or set RESTRICT_EGRESS = no in igate.conf." >&2
    return 0
  fi

  egress_remove_rules
  # Order matters: these are inserted, so the DROP must go in first to end up last.
  sudo iptables -I DOCKER-USER 1 -s "$NETWORK_SUBNET" -j DROP
  sudo iptables -I DOCKER-USER 1 -s "$NETWORK_SUBNET" -p tcp --dport "$port" -j RETURN
  sudo iptables -I DOCKER-USER 1 -s "$NETWORK_SUBNET" -p udp --dport 53 -j RETURN
  sudo iptables -I DOCKER-USER 1 -s "$NETWORK_SUBNET" -p tcp --dport 53 -j RETURN
  sudo iptables -I DOCKER-USER 1 -s "$NETWORK_SUBNET" -m state --state ESTABLISHED,RELATED -j RETURN
  echo "Egress restricted: DNS + tcp/${port} only (from ${NETWORK_SUBNET})"
}

egress_remove_rules() {
  sudo -n true 2>/dev/null || return 0
  local port="${CFG[IGSERVER_PORT]:-14580}"
  sudo iptables -D DOCKER-USER -s "$NETWORK_SUBNET" -m state --state ESTABLISHED,RELATED -j RETURN 2>/dev/null || true
  sudo iptables -D DOCKER-USER -s "$NETWORK_SUBNET" -p tcp --dport 53 -j RETURN 2>/dev/null || true
  sudo iptables -D DOCKER-USER -s "$NETWORK_SUBNET" -p udp --dport 53 -j RETURN 2>/dev/null || true
  sudo iptables -D DOCKER-USER -s "$NETWORK_SUBNET" -p tcp --dport "$port" -j RETURN 2>/dev/null || true
  sudo iptables -D DOCKER-USER -s "$NETWORK_SUBNET" -j DROP 2>/dev/null || true
}

bare_is_running() {
  [[ -f "$BARE_DIREWOLF_PID" ]] && kill -0 "$(cat "$BARE_DIREWOLF_PID")" 2>/dev/null
}

# Signal a process and wait for it to actually be gone. Returns once it is, or
# after SIGKILL if it outstays the limit.
_kill_and_wait() {  # pid [seconds]
  local pid="$1" limit="${2:-10}" waited=0
  kill "$pid" 2>/dev/null || return 0
  while kill -0 "$pid" 2>/dev/null; do
    if (( waited >= limit )); then
      echo "Note: pid ${pid} did not exit after ${limit}s; sending SIGKILL." >&2
      kill -9 "$pid" 2>/dev/null || true
      # Give the kernel a moment to tear the process down and release its devices.
      sleep 1
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done
  return 0
}

# A Direwolf this script did not start, still holding the radio's capture
# device: left by a crash, or by a pidfile that went with the run/ tmpfs. A
# second one against the same card gives a gateway that transmits and hears
# silence, so clear it first. Only one gateway runs per machine here, so a
# Direwolf on our card is ours to stop.
_clear_stray_direwolf() {
  local card pid ours=""
  command -v pgrep >/dev/null || return 0
  card="$(audio_card_number)"
  [[ -n "$card" ]] || return 0
  [[ -f "$BARE_DIREWOLF_PID" ]] && ours="$(cat "$BARE_DIREWOLF_PID" 2>/dev/null || true)"
  for pid in $(pgrep -x direwolf 2>/dev/null || true); do
    [[ -n "$ours" && "$pid" == "$ours" ]] && continue
    if ls -l "/proc/${pid}/fd" 2>/dev/null | grep -q "pcmC${card}D0c"; then
      echo "Note: Direwolf pid ${pid} still holds ALSA card ${card}; stopping it before starting." >&2
      _kill_and_wait "$pid"
    fi
  done
  return 0
}

bare_stop() {
  local pid
  # Waiting matters: `systemctl restart` runs ExecStop then ExecStart, so a stop
  # that returns while Direwolf is still shutting down lets the new Direwolf
  # start against an ALSA capture device the old one has not released yet. The
  # result is a gateway that looks healthy and transmits, and hears nothing.
  if [[ -f "$BARE_DIREWOLF_PID" ]]; then
    pid="$(cat "$BARE_DIREWOLF_PID")"
    _kill_and_wait "$pid"
    rm -f "$BARE_DIREWOLF_PID"
  fi
  if [[ -f "$BARE_RIGCTLD_PID" ]]; then
    pid="$(cat "$BARE_RIGCTLD_PID")"
    _kill_and_wait "$pid"
    rm -f "$BARE_RIGCTLD_PID"
  fi
}

# --- LAN web monitor ---
# igate_web.py runs on the host in both modes, never in the container: it runs
# `deploy_igate.sh monitor` and `is-running`, which run docker, and the only way
# to give a container that is the docker socket — root on the host, handed to
# the one process that listens on the network. On the Pi, igate-web.service runs
# it under systemd instead, and the Pi's igate.local.conf sets WEB_MONITOR = no so
# the two never compete for the port.

# Checked against the command line, not only with kill -0: after a reboot a
# leftover pidfile can name an unrelated process that now has the same number.
web_is_running() {
  local pid
  [[ -f "$WEB_PID" ]] || return 1
  pid="$(cat "$WEB_PID")"
  [[ "$pid" =~ ^[0-9]+$ && -r "/proc/${pid}/cmdline" ]] || return 1
  tr '\0' ' ' < "/proc/${pid}/cmdline" | grep -q 'igate_web\.py'
}

# The address a phone on the same network would use: the source address of the
# default route, which skips docker's bridge addresses that `hostname -I` lists.
lan_address() {
  local ip
  ip="$(ip -4 route get 1.1.1.1 2>/dev/null \
        | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i+1); exit } }')"
  [[ -n "$ip" ]] || ip="$(hostname -I 2>/dev/null | awk '{ print $1 }')"
  [[ -n "$ip" ]] || ip="<this-machine-ip>"
  echo "$ip"
}

web_urls() {
  local port="${CFG[WEB_PORT]:-8080}" bind="${CFG[WEB_BIND]:-0.0.0.0}"
  if [[ "$bind" == 0.0.0.0 ]]; then
    echo "http://localhost:${port}/ on this machine, http://$(lan_address):${port}/ from the LAN"
  else
    echo "http://${bind}:${port}/"
  fi
}

# Optional by design: a monitor that fails to start is reported, never fatal. The
# gateway is already on the air by the time this runs, and a busy port must not
# turn a working `up` into a failed one.
web_up() {
  [[ "${CFG[WEB_MONITOR]:-no}" == yes ]] || return 0
  if web_is_running; then
    echo "Web monitor already running: $(web_urls)"
    return 0
  fi
  if ! command -v python3 >/dev/null; then
    echo "Warning: WEB_MONITOR = yes, but python3 is not installed; web monitor not started." >&2
    return 0
  fi

  mkdir -p "$RUN_DIR"
  : > "$WEB_LOG"
  # nohup execs python3, so $! is the server's own pid. No setsid: it forks when
  # its caller leads a process group, which would leave $! naming a process that
  # has already exited. The server stops its `monitor` pipeline itself on SIGTERM.
  IGATE_WEB_PORT="${CFG[WEB_PORT]:-8080}" IGATE_WEB_BIND="${CFG[WEB_BIND]:-0.0.0.0}" \
    nohup python3 "${SCRIPT_DIR}/igate_web.py" >> "$WEB_LOG" 2>&1 < /dev/null &
  echo $! > "$WEB_PID"

  # igate_web.py prints its "listening on" line only after the socket is bound,
  # so this distinguishes started from about-to-fail on a busy port.
  local i
  for i in $(seq 1 20); do
    grep -q 'listening on' "$WEB_LOG" 2>/dev/null && break
    web_is_running || break
    sleep 0.25
  done

  if web_is_running && grep -q 'listening on' "$WEB_LOG" 2>/dev/null; then
    echo "Web monitor: $(web_urls)"
  else
    echo "Warning: web monitor did not start (gateway unaffected). From ${WEB_LOG}:" >&2
    tail -n 3 "$WEB_LOG" 2>/dev/null | sed 's/^/  /' >&2
    if grep -q 'Address already in use' "$WEB_LOG" 2>/dev/null; then
      echo "  Port ${CFG[WEB_PORT]:-8080} is taken — by an igate_web.py started by hand, or another service." >&2
      echo "  Stop that, or set WEB_PORT in igate.local.conf, then run up again." >&2
    fi
    web_is_running && kill -TERM "$(cat "$WEB_PID")" 2>/dev/null
    rm -f "$WEB_PID"
  fi
}

# Runs whatever WEB_MONITOR now says: a monitor started before the setting was
# turned off must still be stoppable.
web_down() {
  if web_is_running; then
    local pid i
    pid="$(cat "$WEB_PID")"
    kill -TERM "$pid" 2>/dev/null || true
    for i in $(seq 1 20); do
      web_is_running || break
      sleep 0.25
    done
    echo "Web monitor stopped."
  fi
  rm -f "$WEB_PID"
}

# Package names differ by distribution. The hamlib CLI tools (rigctl, rigctld)
# ship as "hamlib" on Fedora but "libhamlib-utils" on Debian and Raspberry Pi OS.
_bare_install() {
  local mgr pkgs
  if command -v apt-get >/dev/null; then
    mgr="apt"; pkgs="direwolf libhamlib-utils alsa-utils gawk"
  elif command -v dnf >/dev/null; then
    mgr="dnf"; pkgs="direwolf hamlib alsa-utils gawk"
  else
    echo "No supported package manager found (apt or dnf)." >&2
    echo "Install manually: direwolf, the hamlib CLI tools, alsa-utils." >&2
    return 1
  fi

  echo "Installing ${pkgs} via ${mgr} (sudo password may be required)..."
  if [[ "$mgr" == apt ]]; then
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $pkgs
  else
    sudo dnf install -y $pkgs
  fi

  echo
  echo "First time only: allow this user to open the serial and audio devices,"
  echo "then log out and back in:"
  echo "  sudo usermod -aG dialout,audio \$USER"
}

# ---------------------------------------------------------------- commands --

cmd_config() {
  load_and_resolve "${1:-}"
  validate_config
  echo "Config OK: ${1:-$DEFAULT_CONFIG}"
  echo
  print_config
}

_docker_build() {
  require_docker
  docker build --label "igate.context=$(image_context_hash)" -t "$IMAGE_NAME" "$SCRIPT_DIR"
}

cmd_build() {
  load_and_resolve "${1:-}"
  if [[ "$MODE" == docker ]]; then _docker_build; else _bare_install; fi
}

_docker_up() {
  if is_running; then
    echo "iGate already running."
    return 0
  fi
  container_exists && docker rm "$CONTAINER_NAME" >/dev/null

  wait_for_radio_devices

  local cat_device="${CFG[CAT_DEVICE]:-}" ptt_device="${CFG[PTT_DEVICE]:-}"
  if [[ "${CFG[CAT]}" == hamlib && ! -e "$cat_device" ]]; then
    echo "Warning: $cat_device does not exist on this host yet (radio unplugged?)." >&2
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig && "$ptt_device" != "$cat_device" && ! -e "$ptt_device" ]]; then
    echo "Warning: $ptt_device does not exist on this host yet (radio unplugged?)." >&2
  fi
  [[ -e /dev/snd ]] || echo "Warning: /dev/snd does not exist on this host (no ALSA audio devices)." >&2

  require_audio_device
  [[ "${CFG[PTT_METHOD]}" == cm108 ]] && require_cm108_device
  apply_audio_levels

  if ! image_current; then
    if image_exists; then
      echo "Image ${IMAGE_NAME} was built from a different Dockerfile or entrypoint.sh; rebuilding."
    fi
    _docker_build
  fi

  render_conf

  local -a group_flags=()
  local dialout_gid audio_gid
  dialout_gid="$(gid_of dialout)"; audio_gid="$(gid_of audio)"
  [[ -n "$dialout_gid" ]] && group_flags+=(--group-add "$dialout_gid")
  [[ -n "$audio_gid" ]] && group_flags+=(--group-add "$audio_gid")
  # The hidraw node's own group, when the udev rule gave it one other than audio.
  if [[ "${CFG[PTT_METHOD]}" == cm108 && -n "$CM108_GID" \
        && "$CM108_GID" != "$audio_gid" && "$CM108_GID" != "$dialout_gid" ]]; then
    group_flags+=(--group-add "$CM108_GID")
  fi

  # Only the device nodes this radio uses, read/write, no mknod: its serial
  # port(s) if it has CAT or serial PTT, its GPIO node if it keys by CM108.
  local -a device_flags=()
  if [[ "${CFG[CAT]}" == hamlib ]]; then
    device_flags+=(--device "${cat_device}:${cat_device}:rw")
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig && "$ptt_device" != "$cat_device" ]]; then
    device_flags+=(--device "${ptt_device}:${ptt_device}:rw")
  fi
  if [[ "${CFG[PTT_METHOD]}" == cm108 ]]; then
    device_flags+=(--device "${CM108_PATH}:${CM108_PATH}:rw")
  fi

  # The entrypoint starts rigctld only for CAT = hamlib, and hands it the PTT
  # port only for PTT_METHOD = rig.
  local -a env_flags=(-e CAT="${CFG[CAT]}" -e PTT_METHOD="${CFG[PTT_METHOD]}")
  if [[ "${CFG[CAT]}" == hamlib ]]; then
    env_flags+=(-e RIG_MODEL="${CFG[RIG_MODEL]}" -e CAT_DEVICE="${cat_device}" -e CAT_BAUD="${CFG[CAT_BAUD]}")
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig ]]; then
    env_flags+=(-e PTT_DEVICE="${ptt_device}" -e PTT_TYPE="${CFG[PTT_TYPE]}")
  fi

  # Audio: pass ONLY this radio's ALSA card, not all of /dev/snd. Passing the
  # whole directory would also hand over the machine's built-in microphone
  # (controlC0/pcmC0D0c), which this container has no business reaching.
  local card snd_node
  card="$(audio_card_number)"
  if [[ -n "$card" ]]; then
    for snd_node in "/dev/snd/controlC${card}" /dev/snd/pcmC${card}D*; do
      [[ -e "$snd_node" ]] && device_flags+=(--device "${snd_node}:${snd_node}:rw")
    done
    # ALSA needs the timer node for its scheduling.
    [[ -e /dev/snd/timer ]] && device_flags+=(--device "/dev/snd/timer:/dev/snd/timer:rw")
  else
    echo "Note: ADEVICE has no numeric card; falling back to passing all of /dev/snd." >&2
    device_flags+=(--device /dev/snd:/dev/snd:rw)
  fi

  if egress_enabled; then
    network_ensure
    egress_apply
  fi

  docker run -d \
    --name "$CONTAINER_NAME" \
    --restart unless-stopped \
    --network "$(egress_enabled && echo "$NETWORK_NAME" || echo bridge)" \
    --user "$(id -u):$(id -g)" \
    --cap-drop=ALL \
    --security-opt no-new-privileges:true \
    --pids-limit=64 \
    --memory=512m \
    --read-only \
    --tmpfs /tmp \
    "${device_flags[@]}" \
    "${group_flags[@]}" \
    "${env_flags[@]}" \
    -v "${RENDERED_CONF}:/etc/direwolf/direwolf.conf:ro" \
    "$IMAGE_NAME" >/dev/null

  sleep 1
  if is_running; then
    echo "iGate up (docker). container=${CONTAINER_NAME}"
    apply_radio_settings
    echo "Watch packet flow: ./deploy_igate.sh monitor"
  else
    echo "Container exited immediately — check: docker logs ${CONTAINER_NAME}" >&2
    exit 1
  fi
}

_bare_up() {
  if bare_is_running; then
    echo "iGate already running (bare-metal, pid $(cat "$BARE_DIREWOLF_PID"))."
    return 0
  fi

  wait_for_radio_devices

  local cat_device="${CFG[CAT_DEVICE]:-}" ptt_device="${CFG[PTT_DEVICE]:-}"
  if [[ "${CFG[CAT]}" == hamlib && ! -e "$cat_device" ]]; then
    echo "Warning: $cat_device does not exist on this host yet (radio unplugged?)." >&2
  fi
  if [[ "${CFG[PTT_METHOD]}" == rig && "$ptt_device" != "$cat_device" && ! -e "$ptt_device" ]]; then
    echo "Warning: $ptt_device does not exist on this host yet (radio unplugged?)." >&2
  fi

  require_audio_device
  _clear_stray_direwolf
  [[ "${CFG[PTT_METHOD]}" == cm108 ]] && require_cm108_device
  apply_audio_levels

  if ! command -v direwolf >/dev/null \
     || { [[ "${CFG[CAT]}" == hamlib ]] && ! command -v rigctld >/dev/null; }; then
    _bare_install
  fi

  render_conf

  # rigctld exists to reach the radio over CAT, so a radio without CAT has none.
  if [[ "${CFG[CAT]}" == hamlib ]]; then
    local -a rig_ptt=()
    if [[ "${CFG[PTT_METHOD]}" == rig ]]; then
      rig_ptt=(-p "$ptt_device" -P "${CFG[PTT_TYPE]}")
    fi
    rigctld \
      -m "${CFG[RIG_MODEL]}" \
      -r "$cat_device" \
      -s "${CFG[CAT_BAUD]}" \
      "${rig_ptt[@]}" \
      -t 4532 \
      -T 127.0.0.1 \
      >> "$BARE_LOG" 2>&1 &
    echo $! > "$BARE_RIGCTLD_PID"

    local i
    for i in $(seq 1 20); do
      kill -0 "$(cat "$BARE_RIGCTLD_PID")" 2>/dev/null || {
        echo "rigctld exited during startup — check ${BARE_LOG} (bad CAT_DEVICE/PTT_DEVICE/RIG_MODEL?)." >&2
        rm -f "$BARE_RIGCTLD_PID"
        exit 1
      }
      (exec 3<>/dev/tcp/127.0.0.1/4532) 2>/dev/null && break
      sleep 0.5
    done
  fi

  # -d i and stdbuf for the same reasons as the container path: without -d i the
  # RF->APRS-IS direction is invisible in the log, and without stdbuf the log is
  # block-buffered so `monitor` lags behind reality.
  # `-l` is read into an array so an unset LOG_DIR contributes no argument at
  # all rather than an empty string, which direwolf would take as a directory.
  #
  # -T timestamps every logged frame, received and transmitted, INSIDE the
  # existing bracket: "[0.3 2026-11-08T21:56:02-0500]" and
  # "[0L 2026-11-08T21:56:02-0500]". Without it the text log carries no time at
  # all, so an archived chunk cannot be dated and an outage cannot be excluded
  # from a rate. Direwolf formats this with localtime_r, while LOG_DIR's daily
  # CSV is named with gmtime_r, so %z is mandatory: it is the only thing that
  # ties the two together. Any parser of this log must accept the timestamp --
  # digi_length_profile.py and linktest_report.py already do.
  local -a logflag=(); mapfile -t logflag < <(build_logdir_flag)
  nohup stdbuf -oL -eL direwolf -c "$RENDERED_CONF" -t 0 -d i \
    -T "%Y-%m-%dT%H:%M:%S%z" "${logflag[@]}" >> "$BARE_LOG" 2>&1 &
  echo $! > "$BARE_DIREWOLF_PID"
  sleep 1

  if bare_is_running; then
    if [[ "${CFG[CAT]}" == hamlib ]]; then
      echo "iGate up (bare-metal). direwolf pid=$(cat "$BARE_DIREWOLF_PID") rigctld pid=$(cat "$BARE_RIGCTLD_PID")"
    else
      echo "iGate up (bare-metal). direwolf pid=$(cat "$BARE_DIREWOLF_PID"), no rigctld (CAT = ${CFG[CAT]})"
    fi
    apply_radio_settings
    echo "Log: ${BARE_LOG}. Watch packet flow: ./deploy_igate.sh monitor"
  else
    echo "direwolf exited immediately — check ${BARE_LOG}" >&2
    # rigctld may still be running. Left behind, it would hold port 4532 and make
    # the next attempt fail in a different, more confusing way — and the Pi's
    # service retries on its own.
    bare_stop
    exit 1
  fi
}

cmd_up() {
  load_and_resolve "${1:-}"
  validate_config
  if [[ "$MODE" == docker ]]; then _docker_up; else _bare_up; fi
  mkdir -p "$RUN_DIR"; : > "$WANTED_MARKER"
  # Also reached when the gateway was already running, which is what restarts
  # the monitor after a reboot: docker brings the container back by itself, but
  # nothing brings back a process on the host.
  web_up
}

_docker_down() {
  require_docker
  if is_running; then
    docker stop "$CONTAINER_NAME" >/dev/null
  fi
  if container_exists; then
    docker rm "$CONTAINER_NAME" >/dev/null
    echo "iGate stopped (docker)."
  else
    echo "iGate not running (docker)."
  fi
}

_bare_down() {
  if bare_is_running; then
    bare_stop
    echo "iGate stopped (bare-metal)."
  else
    bare_stop
    echo "iGate not running (bare-metal)."
  fi
}

cmd_down() {
  load_and_resolve "${1:-}"
  # Before anything is stopped, so a watchdog tick that lands mid-shutdown does
  # not read it as a crash and start everything again.
  rm -f "$WANTED_MARKER"
  # First, so the monitor does not report the gateway's shutdown as an error.
  web_down
  # Stop what is actually running, not only what the mode says should be. The
  # mode now comes from a per-machine file that can be missing or wrong; on a Pi
  # a missing igate.local.conf resolves to docker, and `down` must still stop a
  # bare-metal transmitter there rather than failing to find a docker binary.
  if [[ "$MODE" == docker ]]; then
    # Remembered rather than re-checked: once stopped, bare_is_running is false,
    # and re-testing it would report "nothing to stop" straight after stopping it.
    local stopped_bare=""
    if bare_is_running; then
      echo "Note: DEPLOY_MODE is docker (from ${CFG_SRC[DEPLOY_MODE]}), but a bare-metal gateway is running — stopping it." >&2
      _bare_down
      stopped_bare=yes
    fi
    if command -v docker >/dev/null; then
      _docker_down
    elif [[ -z "$stopped_bare" ]]; then
      echo "Nothing to stop: no bare-metal gateway is running and docker is not installed."
    fi
  else
    _bare_down
  fi
}

# Liveness is mode-specific — a container in docker mode, pidfiles in bare-metal.
# Anything that needs to know must go through here rather than guessing, or it
# gets one of the two modes wrong. Sets STATE_RUNNING and STATE_DETAIL.
_gather_state() {
  STATE_RUNNING="false"; STATE_DETAIL=""
  if [[ "$MODE" == docker ]]; then
    require_docker
    if is_running; then
      STATE_RUNNING="true"
      STATE_DETAIL="$(docker ps --filter "name=^/${CONTAINER_NAME}$" --format '{{.Names}}  {{.Status}}')"
    fi
  else
    if bare_is_running; then
      STATE_RUNNING="true"
      if [[ "${CFG[CAT]}" == hamlib ]]; then
        STATE_DETAIL="direwolf pid $(cat "$BARE_DIREWOLF_PID"), rigctld pid $(cat "$BARE_RIGCTLD_PID" 2>/dev/null || echo '?')"
      else
        STATE_DETAIL="direwolf pid $(cat "$BARE_DIREWOLF_PID"), no rigctld (CAT = ${CFG[CAT]})"
      fi
    fi
  fi
}

# Machine-readable liveness with no side effects: `status` also rewrites
# run/status.html, which makes it unsuitable for anything that polls (the web
# monitor does, every 15 seconds). Exit status is the answer; the detail line is
# for display.
cmd_is_running() {
  load_and_resolve "${1:-}"
  _gather_state
  if [[ "$STATE_RUNNING" == "true" ]]; then
    echo "$STATE_DETAIL"
    return 0
  fi
  echo "not running"
  return 1
}

# --- watchdog: bringing the gateway back without a human ---
# systemd restarts `up` when it fails, which covers a radio that is missing at
# boot. It does not cover the two failures seen in service, both of which leave
# the unit "active" while nothing is being gated:
#
#   1. The USB interface is unplugged and replugged. It may come back as a
#      different ALSA card, and Direwolf is holding the old one.
#   2. The USB device is reset in place, by RF ingress on the cable or by the
#      kernel. lsusb still lists it, but Direwolf's open handle is dead and it
#      logs "Audio input device 0 error code -19" until it is restarted.
#
# So this runs on a timer, and on a udev event when a sound card appears.

# The ALSA card Direwolf was actually started with, read back from the config it
# was started from rather than from what the config files resolve to now.
running_card() {
  local line
  [[ -f "$RENDERED_CONF" ]] || return 0
  while IFS= read -r line; do
    if [[ "$line" =~ ^ADEVICE[[:space:]]+[a-z]*hw:([0-9]+) ]]; then
      printf '%s\n' "${BASH_REMATCH[1]}"
      return 0
    fi
  done < "$RENDERED_CONF"
  return 0
}

# How many "device gone" complaints Direwolf has logged. Errno 19 (ENODEV) is
# what a reset device gives back on an already-open handle.
audio_error_count() {
  local window="${1:-120}"
  if [[ "$MODE" == docker ]]; then
    command -v docker >/dev/null || { echo 0; return 0; }
    docker logs --since "${window}s" "$CONTAINER_NAME" 2>&1 |
      grep -c -e 'error code -19' -e 'No such device' || true
  else
    [[ -f "$BARE_LOG" ]] || { echo 0; return 0; }
    grep -c -e 'error code -19' -e 'No such device' "$BARE_LOG" || true
  fi
  return 0
}

# How many frames Direwolf has decoded off the air. Every decode logs an
# "audio level" line; keepalives and APRS-IS traffic do not. A radio that is
# switched off, retuned or turned down leaves this flat while everything else
# about the gateway still looks healthy — which is the one failure a radio with
# no CAT cannot report any other way.
rf_decode_count() {
  local window="${1:-120}"
  if [[ "$MODE" == docker ]]; then
    command -v docker >/dev/null || { echo 0; return 0; }
    docker logs --since "${window}s" "$CONTAINER_NAME" 2>&1 | grep -c 'audio level' || true
  else
    [[ -f "$BARE_LOG" ]] || { echo 0; return 0; }
    grep -c 'audio level' "$BARE_LOG" || true
  fi
  return 0
}

# Minutes of RF silence before the watchdog says so. 0 turns it off.
rf_quiet_minutes() { printf '%s' "${CFG[RF_QUIET_MINUTES]:-30}"; }

_wd_state_get() {  # key
  local line
  [[ -f "$WATCHDOG_STATE" ]] || return 0
  while IFS= read -r line; do
    [[ "$line" == "$1="* ]] && { printf '%s\n' "${line#*=}"; return 0; }
  done < "$WATCHDOG_STATE"
  return 0
}

_wd_state_set() {  # key value
  local line out=""
  if [[ -f "$WATCHDOG_STATE" ]]; then
    while IFS= read -r line; do
      [[ "$line" == "$1="* ]] || out+="${line}"$'\n'
    done < "$WATCHDOG_STATE"
  fi
  out+="$1=$2"$'\n'
  mkdir -p "$RUN_DIR"
  printf '%s' "$out" > "$WATCHDOG_STATE"
}

# A restart takes up to DEVICE_WAIT seconds and interrupts whatever is being
# gated, so no more than one every WATCHDOG_MIN_INTERVAL seconds. A radio that
# is genuinely broken then gets one attempt every few minutes instead of a loop.
WATCHDOG_MIN_INTERVAL=180

_wd_restart() {  # reason
  local now last
  now="$(date +%s)"
  last="$(_wd_state_get last_restart)"
  if [[ -n "$last" ]] && (( now - last < WATCHDOG_MIN_INTERVAL )); then
    echo "watchdog: ${1} — waiting, last restart was $(( now - last ))s ago"
    return 0
  fi
  _wd_state_set last_restart "$now"
  echo "watchdog: ${1} — restarting the gateway"
  # The audio-error tally belongs to the process about to be replaced; take the
  # baseline now so the same errors do not trigger the next check too.
  _wd_state_set audio_errors "$(audio_error_count)"
  _wd_do_restart
  echo "watchdog: restart complete"
}

# Where the gateway is a systemd service, restart it through systemd: the new
# Direwolf then belongs to that unit's cgroup and not to the watchdog's, which
# would take it down again when the watchdog run ends. Falls back to doing the
# work here, which is the path on a laptop started from cron.
_wd_do_restart() {
  local unit=aprs-igate.service
  if command -v systemctl >/dev/null 2>&1 && systemctl cat "$unit" >/dev/null 2>&1; then
    if systemctl restart "$unit" 2>/dev/null; then
      echo "watchdog: restarted ${unit}"
      return 0
    fi
    # The Pi image gives this account exactly this one sudo command.
    if sudo -n systemctl restart "$unit" 2>/dev/null; then
      echo "watchdog: restarted ${unit} (sudo)"
      return 0
    fi
    echo "watchdog: cannot restart ${unit} through systemd; restarting it directly instead" >&2
  fi
  cmd_down "$WATCHDOG_CONFIG" || true
  cmd_up "$WATCHDOG_CONFIG"
}

WATCHDOG_CONFIG=""

cmd_watchdog() {
  WATCHDOG_CONFIG="${1:-}"
  load_and_resolve "$WATCHDOG_CONFIG"

  # Nothing to watch over until `up` has succeeded once. Silent, because this
  # runs every minute whether or not the gateway was ever started here.
  [[ -f "$WANTED_MARKER" ]] || return 0

  local missing running_at resolved_at errors last_errors
  resolve_auto_adevice
  missing="$(radio_devices_missing)"
  if [[ -n "$missing" ]]; then
    # The radio is not there at all. Restarting would only burn DEVICE_WAIT and
    # fail; when it comes back, the checks below pick it up on the next tick.
    # Said once, not once a minute for as long as the radio is unplugged.
    if [[ "$(_wd_state_get missing)" != "$missing" ]]; then
      echo "watchdog: waiting for the radio (missing: ${missing})"
      _wd_state_set missing "$missing"
    fi
    _wd_state_set audio_errors 0
    # Forget the last restart. The rate limit is there to stop a loop on a radio
    # that is broken in place; a radio that has gone away and come back is a new
    # situation, and the restart it needs should not wait out a limit set by
    # something that happened before it was unplugged.
    _wd_state_set last_restart ""
    return 0
  fi
  if [[ -n "$(_wd_state_get missing)" ]]; then
    echo "watchdog: the radio is back"
    _wd_state_set missing ""
  fi

  _gather_state
  if [[ "$STATE_RUNNING" != "true" ]]; then
    _wd_restart "the gateway should be running and is not"
    return 0
  fi

  # Replugged, possibly into another port: Direwolf is holding a card number
  # that is no longer this radio's.
  running_at="$(running_card)"
  resolved_at="$(audio_card_number)"
  if [[ -n "$running_at" && -n "$resolved_at" && "$running_at" != "$resolved_at" ]]; then
    _wd_restart "the radio is on ALSA card ${resolved_at} now, Direwolf is using card ${running_at}"
    return 0
  fi

  # Reset in place: the device is listed, the card number has not moved, and
  # Direwolf is still alive — but its handle is dead and it says so in the log.
  errors="$(audio_error_count)"
  last_errors="$(_wd_state_get audio_errors)"
  if [[ "$MODE" == docker ]]; then
    # A time window, so there is nothing to compare against.
    (( errors > 0 )) && { _wd_restart "Direwolf is logging audio device errors (${errors} in the last 2 minutes)"; return 0; }
  else
    # A running total. A smaller number than last time means the log rotated,
    # not that errors were undone.
    if [[ -n "$last_errors" ]] && (( errors > last_errors )); then
      _wd_state_set audio_errors "$errors"
      _wd_restart "Direwolf logged $(( errors - last_errors )) new audio device errors"
      return 0
    fi
    _wd_state_set audio_errors "$errors"
  fi

  # Everything above says the gateway is healthy. This is the one thing left
  # that it cannot see: the radio is off, retuned, turned down, or its antenna
  # is disconnected. Direwolf keeps beaconing into a dead radio and reports
  # itself as running. There is nothing to restart — a restart does not switch a
  # radio on — so this only says so, once.
  _wd_check_rf_quiet
  return 0
}

_wd_check_rf_quiet() {
  local limit_min decodes last_decodes since now quiet_for
  limit_min="$(rf_quiet_minutes)"
  (( limit_min > 0 )) || return 0

  now="$(date +%s)"
  decodes="$(rf_decode_count $(( limit_min * 60 )))"
  last_decodes="$(_wd_state_get decodes)"

  # Docker counts a window, so any decode at all means it is hearing. Bare-metal
  # counts a running total, so a change means it is hearing; a total that falls
  # is a rotated log, which also counts as activity rather than as silence.
  local heard=no
  if [[ "$MODE" == docker ]]; then
    (( decodes > 0 )) && heard=yes
  else
    [[ -z "$last_decodes" || "$decodes" != "$last_decodes" ]] && heard=yes
  fi

  if [[ "$heard" == yes ]]; then
    _wd_state_set decodes "$decodes"
    _wd_state_set decodes_at "$now"
    if [[ "$(_wd_state_get rf_quiet)" == yes ]]; then
      echo "watchdog: hearing RF again"
      _wd_state_set rf_quiet ""
    fi
    return 0
  fi

  since="$(_wd_state_get decodes_at)"
  if [[ -z "$since" ]]; then
    # First silent check: start the clock rather than warning about a gap that
    # may have happened before anything was watching.
    _wd_state_set decodes_at "$now"
    return 0
  fi
  quiet_for=$(( (now - since) / 60 ))
  if (( quiet_for >= limit_min )) && [[ "$(_wd_state_get rf_quiet)" != yes ]]; then
    echo "watchdog: nothing decoded from RF in ${quiet_for} minutes. The gateway is fine —"
    echo "watchdog:   check the radio is switched on and charged, still on the right"
    echo "watchdog:   frequency, volume up, and its antenna connected."
    _wd_state_set rf_quiet yes
  fi
  return 0
}

# Reported from the watchdog's state file, which is where the last-decode time
# is recorded. Nothing has written it if the watchdog has never run here.
rf_last_heard_desc() {
  local since now mins
  since="$(_wd_state_get decodes_at)"
  [[ -n "$since" ]] || { echo "not tracked yet (the watchdog records this; it may not have run here)"; return 0; }
  now="$(date +%s)"; mins=$(( (now - since) / 60 ))
  if (( mins < 1 )); then
    echo "less than a minute ago"
  elif [[ "$(_wd_state_get rf_quiet)" == yes ]]; then
    echo "${mins} minutes ago — check the radio is on, tuned and turned up"
  else
    echo "${mins} minutes ago"
  fi
}

cmd_status() {
  load_and_resolve "${1:-}"
  local running detail
  _gather_state
  running="$STATE_RUNNING"; detail="$STATE_DETAIL"

  if [[ "$running" == "true" ]]; then
    echo "iGate running (${MODE}): ${detail}"
    echo "Last RF decode: $(rf_last_heard_desc)"
  else
    echo "iGate not running (${MODE})."
  fi
  if web_is_running; then
    echo "Web monitor running: $(web_urls)"
  elif [[ "${CFG[WEB_MONITOR]:-no}" == yes ]]; then
    echo "Web monitor not running (WEB_MONITOR = yes; ./deploy_igate.sh up starts it)."
  fi

  render_status_html "$running" "$detail"
  echo "Status page: file://${STATUS_HTML}"
}

cmd_logs() {
  load_and_resolve "${1:-}"
  if [[ "$MODE" == docker ]]; then
    require_docker
    container_exists || { echo "No container yet — run './deploy_igate.sh up' first." >&2; exit 1; }
    docker logs -f "$CONTAINER_NAME"
  else
    [[ -f "$BARE_LOG" ]] || { echo "No log yet — run './deploy_igate.sh up' first." >&2; exit 1; }
    # -F, not -f: follow the name, so a rotated log is reopened rather than
    # followed into the void.
    tail -F "$BARE_LOG"
  fi
}

# Annotate Direwolf's raw output into plain-language packet flow.
#
# The important thing this fixes: Direwolf prints "[ig>tx]" when a packet
# ARRIVES from APRS-IS, before the whitelist runs — NOT when it transmits.
# The real transmit line is "[0L]". Reading "[ig>tx]" as "transmitted" makes
# the whitelist look broken when it is working correctly. So this pairs them:
# an [ig>tx] followed by [0L] is GATED, an [ig>tx] with nothing after is DROP.
# gawk specifically, not whatever "awk" happens to be. strftime() is a gawk
# extension and Debian-family systems (Raspberry Pi OS included) ship mawk as
# the default awk, which rejects the program at parse time and silently emits
# nothing — a monitor that shows no packets looks like a dead gateway.
require_gawk() {
  command -v gawk >/dev/null && return 0
  echo "monitor requires gawk (the default 'awk' on this system lacks strftime)." >&2
  if command -v apt-get >/dev/null; then
    echo "  Install it with: sudo apt-get install -y gawk" >&2
  elif command -v dnf >/dev/null; then
    echo "  Install it with: sudo dnf install -y gawk" >&2
  fi
  echo "  Meanwhile './deploy_igate.sh logs' shows the raw, unannotated log" >&2
  echo "  (note that it does NOT redact the APRS-IS passcode)." >&2
  exit 1
}

monitor_filter() {
  gawk -v use_color="$1" -v show_detail="$2" '
    function ts()   { return strftime("%H:%M:%S") }
    function C(c,s) { return use_color ? "\033[" c "m" s "\033[0m" : s }
    # fflush is required: gawk block-buffers when stdout is a pipe, which
    # would make a live monitor emit nothing until the buffer filled.
    function emit(color, label, text) {
      printf "%s  %s  %s\n", ts(), C(color, label), text
      fflush()
    }
    # Direwolf prints the human-readable decode BETWEEN the received frame and
    # the "gated up" line. Buffer it so the output reads in a sensible order:
    #   RF RX  ->  RF->IS UP  ->  decoded
    function flushdetail(   i) {
      for (i = 1; i <= ndetail; i++) {
        if (show_detail) { printf "                       %s\n", C("0;90", detail[i]) }
      }
      ndetail = 0
      fflush()
    }
    # Pairing [ig>tx] with [0L] cannot assume they alternate. Direwolf accepts
    # packets from APRS-IS as they arrive but transmits under IGTXLIMIT, so the
    # real log looks like  ig>tx, 0L, ig>tx, ig>tx, 0L, 0L  — and matching by
    # position labels a gated packet as dropped and vice versa. Match on the
    # payload instead, and keep a queue rather than one slot.
    #
    # The two forms carry the same payload in different wrappers:
    #   [ig>tx] SMS>APOSMS,TCPIP*,qAC,WA7BF::KD3CCO-7 :hello{50
    #   [0L]    KD3CCO-10>APDW17:}SMS>APOSMS,TCPIP,KD3CCO-10*::KD3CCO-7 :hello{50
    # Strip the AX.25 header, then the third-party "}" wrapper and its header,
    # and both reduce to  :KD3CCO-7 :hello{50
    function payload(s,   i, rest) {
      i = index(s, ":"); if (i == 0) return s
      rest = substr(s, i + 1)
      if (substr(rest, 1, 1) == "}") {
        rest = substr(rest, 2)
        i = index(rest, ":")
        if (i > 0) rest = substr(rest, i + 1)
      }
      return rest
    }
    function addpending(text) {
      ptail++
      pkey[ptail] = payload(text); ptext[ptail] = text; ptime[ptail] = systime()
    }
    # A packet is only known to have been dropped by the absence of a [0L], so
    # it can only be declared after waiting longer than the transmit queue could
    # plausibly hold it. Too short and a gated packet is reported as dropped.
    function expirepending(   i) {
      for (i = phead; i <= ptail; i++) {
        if (pkey[i] == "") continue
        if (systime() - ptime[i] >= drop_after) {
          emit("1;31", "IS DROP  ", ptext[i]); pkey[i] = ""; ptext[i] = ""
        }
      }
      while (phead <= ptail && pkey[phead] == "") phead++
    }
    function matchpending(text,   k, i) {
      k = payload(text)
      for (i = phead; i <= ptail; i++) {
        if (pkey[i] == k) { matched = ptext[i]; pkey[i] = ""; ptext[i] = ""; return 1 }
      }
      return 0
    }
    function flushallpending(   i) {
      for (i = phead; i <= ptail; i++)
        if (pkey[i] != "") emit("1;31", "IS DROP  ", ptext[i])
      phead = ptail + 1
    }
    BEGIN { ndetail = 0; collecting = 0; phead = 1; ptail = 0; drop_after = 15 }

    # --- redaction ---
    # Direwolf echoes its APRS-IS login, which contains the passcode in clear
    # text. Never render it: the whole point of igate.secrets is to keep that
    # value out of sight. (It is still present in the raw `logs` output.)
    /pass [0-9]+/ {
      flushdetail(); collecting = 0; expirepending()
      sub(/pass [0-9]+/, "pass ****")
      emit("0;35", "IS LOGIN ", $0)
      next
    }

    # --- noise ---
    /^\[rx>ig\] #/                                { next }   # APRS-IS keepalive
    /^Rx IGate: Truncated information part at CR/ { next }

    # --- events ---
    /^\[rx>ig\]/ {
      expirepending(); emit("1;35", "RF->IS UP", substr($0, 9))
      collecting = 0; flushdetail(); next
    }
    /^\[ig>tx\]/ { flushdetail(); collecting = 0; expirepending(); addpending(substr($0, 9)); next }
    /^\[0L[^]]*\]/ {
      flushdetail(); collecting = 0
      body = $0; sub(/^\[[^]]*\][ ]?/, "", body)
      if (matchpending(body)) { emit("1;32", "IS GATED ", matched) }
      else                    { emit("1;36", "TX LOCAL ", body) }
      expirepending(); next
    }
    /^\[0\.[0-9]+[^]]*\]/ {
      flushdetail(); expirepending()
      sub(/^\[[^]]*\][ ]?/, "")
      emit("1;34", "RF RX    ", $0)
      collecting = 1; next
    }
    /^\[ig\]/ { flushdetail(); collecting = 0; expirepending(); emit("0;35", "IS SERVER", substr($0, 6)); next }

    # --- state and problems ---
    /Audio input level is too low|Audio input level is too high|[Ee]rror|ERROR|No such device|failed/ {
      flushdetail(); collecting = 0; expirepending(); emit("1;33", "WARN     ", $0); next
    }
    /Now connected to IGate|Attached to KISS|Ready to accept/ {
      flushdetail(); collecting = 0; expirepending(); emit("0;32", "INFO     ", $0); next
    }

    # --- decode detail belonging to the frame above ---
    /^[[:space:]]*$/ { flushdetail(); collecting = 0; next }

    # Anything still queued at end of input never got its [0L], so it was dropped.
    END { flushdetail(); flushallpending() }
    {
      if (collecting && ndetail < 12) { detail[++ndetail] = $0 }
    }
  '
}

cmd_monitor() {
  load_and_resolve "${1:-}"
  require_gawk
  local use_color=1 show_detail=1
  [[ -t 1 ]] || use_color=0
  # "monitor raw" hides Direwolf's decoded interpretation of each frame.
  [[ "${2:-}" == "raw" || "${1:-}" == "raw" ]] && show_detail=0

  cat <<'LEGEND'
Packet flow monitor.  Ctrl-C to stop.

  RF RX      heard on the air and decoded
  RF->IS UP  heard on RF and gated UP to APRS-IS by THIS station
  IS GATED   came from APRS-IS, matched the whitelist, TRANSMITTED
  IS DROP    came from APRS-IS, did NOT match the whitelist, dropped
  TX LOCAL   transmitted from this station (beacon or injected packet)
  IS SERVER  APRS-IS server chatter        WARN/INFO  problems and state
  IS LOGIN   APRS-IS login handshake (passcode redacted)

  Indented gray lines are Direwolf's decode of the frame above
  ("monitor raw" hides them).

LEGEND

  if [[ "$MODE" == docker ]]; then
    require_docker
    container_exists || { echo "No container yet — run './deploy_igate.sh up' first." >&2; exit 1; }
    docker logs -f --tail 30 "$CONTAINER_NAME" 2>&1 | monitor_filter "$use_color" "$show_detail"
  else
    [[ -f "$BARE_LOG" ]] || { echo "No log yet — run './deploy_igate.sh up' first." >&2; exit 1; }
    # -F, not -f: the log is rotated underneath this (hourly on the Pi image).
    # Following the descriptor survives copytruncate but nothing else; following
    # the name survives both, and a monitor that silently stops following is
    # indistinguishable from a quiet band.
    tail -F -n 30 "$BARE_LOG" | monitor_filter "$use_color" "$show_detail"
  fi
}

# run/ is a tmpfs mount point on the Raspberry Pi image. "rm -rf" on a mount
# point empties it and then fails with EBUSY trying to unlink the directory,
# which aborts the rest of an uninstall. The mount belongs to /etc/fstab, not to
# this script, so empty it and leave it.
_clear_run_dir() {
  [[ -d "$RUN_DIR" ]] || return 0
  local dev parent_dev
  dev="$(stat -c %d "$RUN_DIR" 2>/dev/null || echo x)"
  parent_dev="$(stat -c %d "$(dirname "$RUN_DIR")" 2>/dev/null || echo y)"
  if [[ "$dev" != "$parent_dev" ]]; then
    find "$RUN_DIR" -mindepth 1 -delete 2>/dev/null || true
    echo "Emptied ${RUN_DIR} (it is a separate mount; left mounted)."
  else
    rm -rf "$RUN_DIR"
  fi
}

cmd_audio() {
  load_and_resolve "${1:-}"
  local card; card="$(audio_card_number)"
  if [[ -z "$card" ]]; then
    echo "Cannot parse a card number from ADEVICE='${CFG[ADEVICE]:-}'." >&2
    exit 1
  fi

  echo "ALSA card ${card} (from ADEVICE=${CFG[ADEVICE]})"
  echo "Configured: TX_AUDIO_LEVEL=${CFG[TX_AUDIO_LEVEL]:-unset}  RX_AUDIO_LEVEL=${CFG[RX_AUDIO_LEVEL]:-unset}"
  echo
  if command -v amixer >/dev/null; then
    echo "Mixer controls and their ranges:"
    # The range is the point: a bare number in igate.conf is meaningless without
    # it, and amixer clamps a too-large value silently rather than complaining.
    printf '  %-34s %-9s %-26s %s\n' NAME TYPE RANGE CURRENT
    amixer -c "$card" contents 2>/dev/null \
      | gawk '
          /^numid=/ { name=$0; sub(/.*name=/,"",name); gsub(/'"'"'/,"",name); type=""; rng="" }
          /^[[:space:]]*; type=/ {
            type=$0; sub(/.*type=/,"",type); sub(/,.*/,"",type)
            if ($0 ~ /min=/) { rng=$0; sub(/.*min=/,"min=",rng) }
          }
          /^[[:space:]]*: values=/ {
            v=$0; sub(/.*values=/,"",v)
            if (name != "") printf "  %-34s %-9s %-26s %s\n", name, type, rng, v
            name=""
          }
        ' || true
  else
    echo "amixer not found (install alsa-utils)." >&2
  fi

  echo
  if command -v amixer >/dev/null; then
    amixer -c "$card" cget name="${CFG[MIXER_RX_CONTROL]:-Mic Capture Volume}" 2>/dev/null | gawk '
      /min=/ { for (i=1; i<=NF; i++) { } ; m=$0; sub(/.*max=/,"",m); sub(/,.*/,"",m); max=m }
      /: values=/ { v=$0; sub(/.*values=/,"",v); sub(/,.*/,"",v); cur=v }
      END {
        if (max == "" || cur == "") { exit }
        printf "Capture gain: %s of %s", cur, max
        if (cur+0 >= max+0) {
          print " — AT MAXIMUM. This knob is exhausted; raise the radio'"'"'s output level."
        } else {
          printf " (%.0f%% of range) — headroom remains here.\n", 100*cur/max
        }
      }'
  fi

  echo
  echo "What Direwolf actually reports for received audio:"
  if [[ -f "$BARE_LOG" ]]; then
    grep -oE 'audio level = [0-9]+' "$BARE_LOG" | tail -20 \
      | gawk '{ lvl[NR]=$4; sum+=$4; if ($4>max) max=$4 }
              END { if (NR) printf "  last %d readings: mean %.1f, peak %d\n", NR, sum/NR, max
                    else print "  no readings yet — is anything being decoded?" }'
  else
    echo "  no log yet (docker mode: use 'docker logs ${CONTAINER_NAME} | grep \"audio level\"')"
  fi

  cat <<'GUIDE'

Direwolf advises a received audio level around 50, and warns below that. Treat it
as advisory, not a fault: 1200 baud AFSK is robust, 16-bit samples at 5-10% of
full scale still carry ~12 bits, and a station reporting 4-9 may decode
everything it can hear. The figure also varies with how strong the recently heard
stations were, so two samples at identical gain can differ by 2x.

A low reading is only worth acting on if it costs decodes. Establish that first:
count decodes over a fixed window, change ONE thing, count again. Comparing
against a neighboring iGate on aprs.fi over the same period is the strongest
check available. Note that raising a radio output level when capture gain is
already at maximum can only move toward clipping, which does degrade decoding.

Two knobs, and the second is usually the one that matters:

  1. RX_AUDIO_LEVEL in the radio profile — the codec's capture gain. Write it as a
     percentage ("80%") rather than a bare number; the raw scale differs between
     devices and amixer clamps a too-large value without saying so. Compare the
     configured value against the ranges above: if it is already at max, this
     knob is exhausted and the level cannot be raised here.

  2. The radio's own USB audio output level. On a Yaesu that is a menu item
     (USB AF OUTPUT LEVEL or similar). If the codec gain is at maximum and
     Direwolf still reports a low level, this is what is limiting it.

After each change: sudo systemctl restart aprs-igate  (or ./deploy_igate.sh restart)
then leave the monitor running for a few minutes and re-run this command.

TRANSMIT SIDE: calibrating deviation.

TX_AUDIO_LEVEL in the radio profile sets how hard the interface drives the
radio, and that sets deviation. Target is 2.5-3.0 kHz peak for 1200-baud AFSK
on a 5 kHz wide-FM channel. This is a calibration: measure, adjust, repeat.

STEP 1. Transmit something steady. Stop the gateway first (the sound card takes
one user at a time), and transmit into a dummy load or on an unused simplex
frequency -- this is an unmodulated carrier, not something to put on 144.390:

  sudo systemctl stop aprs-igate
  direwolf -c run/direwolf.conf -x m      # steady 1200 Hz mark; -x s = space,
                                          # -x a = alternating, -x p = PTT only
  sudo systemctl start aprs-igate

STEP 2. Read the occupied bandwidth off any receiver's band scope, at a span
wide enough to show both edges. 20 kHz is comfortable on 2 m.

STEP 3. Solve for deviation with Carson's rule:

       BW = 2 (dF + Fmax)      so      dF = BW/2 - Fmax

  Fmax is 2200 Hz, the higher APRS tone. So a 10 kHz trace is 2.8 kHz deviation.

STEP 4. Change TX_AUDIO_LEVEL and go back to step 1, until the answer lands
between 2.5 and 3.0 kHz. Run it even if the first reading is already in band --
the same interface on a different radio, or the same radio on a different input,
lands somewhere else entirely.

A deviation meter does steps 2 and 3 directly and is the better instrument. The
band scope reaches the same answer with equipment most stations already have.

The Bessel null is a third way, needing only a spectrum display: an FM carrier
disappears at a modulation index of 2.405, so a 1200 Hz mark tone nulls its
carrier at exactly 2.89 kHz deviation. Raise TX_AUDIO_LEVEL until the carrier
collapses into the noise and the level is calibrated against a constant. Do not
use the space tone -- its first null would need 5.29 kHz, past the channel limit.

Two things that will mislead you:

  * A handheld transmitting in the same room reads a meaningless width. That is
    the receiver's front end compressing, not the handheld's deviation. Only a
    signal arriving at a normal level can be measured this way.
  * The reading is tighter than the rule. Against gridlines every 4 kHz the trace
    edges are good to about 100 Hz, which is 50 Hz of deviation; the loose term
    is Carson's rule itself, which describes the bandwidth holding ~98% of the
    power.

Why the upper bound: it is headroom, not a cliff. Nothing falls outside the
receiver's IF filter at 3 kHz -- Carson puts 2.8 kHz at 10.0 kHz occupied and
5 kHz at 14.4, against an IF commonly around 15 kHz. What goes wrong above the
target is that the radio's voice processing starts acting on the data:
pre-emphasis, the deviation limiter clipping near 5 kHz, and the splatter filter
behind it. All of it assumes clipped speech still sounds right. AFSK is two tones
whose balance has to survive, and one bad bit fails the CRC and discards the
whole frame.

The Digirig feeds a microphone input, so pre-emphasis boosts the 2200 Hz tone
and it reaches the limiter first. Once limiting, more level buys distortion
rather than deviation.
GUIDE
}

# Recent gateway log lines, in either mode. The self-test reads the log rather
# than the monitor pipeline so that a broken monitor cannot make a working
# gateway look failed — which is a failure mode this project has already had.
# One row per self-test: did the gated frame come back, and off whose first
# hop. Appended to a TSV and deliberately kept OUT of the pass/fail logic.
# _selftest_repeats documents why gated frames must not drive the verdict (a
# burst of them starved the repeat window on 2026-10-13), and the open question
# in this project needs exactly the denominator that only banking every run can
# build. So this records and does not decide.
#
# Length is the on-air figure digi_length_profile.py and linktest_sweep.py
# already use: 7 per address, control, PID, information, flag, FCS, flag.
# Anything else produces numbers that cannot be compared with the tables
# already banked.
_selftest_echo_record() {   # text msgid
  local text="$1" id="$2" dir="${CFG[LOG_DIR]:-}" out row
  [[ -z "$dir" ]] && return 0
  [[ "$dir" = /* ]] || dir="${SCRIPT_DIR}/${dir}"
  [[ -d "$dir" ]] || return 0
  out="${dir}/gated-echoes.tsv"
  row="$(_selftest_log 900 | ET_TEXT="$text" ET_MINE="${CFG[MYCALL]}" python3 -c '
import os, re, sys
ALIAS = re.compile(r"^(WIDE|TRACE|RELAY|ECHO|GATE|TEMP)[0-9]*(-[0-9]+)?$", re.I)
want = os.environ["ET_TEXT"]
mine = os.environ["ET_MINE"] + ">"
sent = None
hop1 = ""
echoed = False
for line in sys.stdin:
    if want not in line or not line.startswith("[0"):
        continue
    body = line.split("]", 1)[-1].strip()
    head, _, info = body.partition(":")
    info = info.split("<0x")[0]
    # Only our own frames. Other gateways gate the same message to RF and this
    # station copies theirs; those are not echoes of our transmission.
    if not head.startswith(mine):
        continue
    digis = head.split(",")[1:]
    if line.startswith("[0L"):
        sent = (7 * (2 + len(digis)) + 1 + 1 + len(info) + 4, len(digis), len(info))
        continue
    echoed = True
    if not hop1:
        for hop in digis:
            call = hop.strip().rstrip("*")
            if call and not ALIAS.match(call):
                hop1 = call
                break
if sent:
    # "unattributed" is a repeat whose path carries no real callsign, which a
    # digipeater running UIFLOOD NOID produces. It is still a repeat.
    print("%d\t%d\t%d\t%s\t%s" % (sent[0], sent[1], sent[2],
                                    "yes" if echoed else "no",
                                    hop1 or ("unattributed" if echoed else "")))
' 2>/dev/null || true)"
  [[ -z "$row" ]] && return 0
  [[ -f "$out" ]] || printf 'iso\tmsgid\tonair\tdigis\tinfolen\trepeated\thop1\n' > "$out"
  printf '%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$id" "$row" >> "$out"
}

_selftest_log() {  # seconds-back
  local since="${1:-300}"
  if [[ "$MODE" == docker ]]; then
    docker logs --since "${since}s" "$CONTAINER_NAME" 2>&1 || true
  else
    [[ -f "$BARE_LOG" ]] && tail -n 2000 "$BARE_LOG" || true
  fi
}

cmd_selftest() {
  # Every other subcommand takes an optional config file as its first argument,
  # so `selftest KD3CCO-7` would otherwise try to load a callsign as a config
  # file and fail with a baffling message. A first argument that is not an
  # existing file, and looks like a callsign, is the target.
  local cfgfile="${1:-}" target="${2:-}"
  if [[ -n "$cfgfile" && ! -f "$cfgfile" && "$cfgfile" =~ ^[A-Za-z0-9]{3,6}(-[0-9]{1,2})?$ ]]; then
    target="$cfgfile"; cfgfile=""
  fi
  load_and_resolve "$cfgfile"
  target="${target:-${CFG[SELFTEST_TO]:-}}"
  # Default to an SSID of the login callsign, NOT the login callsign itself.
  # An APRS-IS server does not send a client a packet whose source callsign
  # matches that client's own login, so a test sent as IGLOGIN_CALL is
  # accepted, distributed to the whole network, and never routed back to this
  # gateway — which looks exactly like a broken IGFILTER and is not.
  # -15: -1 is the digi-pi-ter's callsign (see SELFTEST_FROM in igate.conf).
  local from="${CFG[SELFTEST_FROM]:-${CFG[IGLOGIN_CALL]:-}-15}"
  local timeout="${CFG[SELFTEST_TIMEOUT]:-120}"

  # --- what this proves, and what it refuses to guess -------------------
  #
  # A beacon proves the transmitter keys. It does not prove that a message
  # from the internet reaches a radio and is acknowledged, which is the thing
  # this station exists to do. The difference is not academic: this gateway
  # has spent hours beaconing to the map with a transmitter that could not
  # deliver anything, and nothing noticed.
  #
  # So this exercises the whole chain and reports which link failed:
  #
  #   1. APRS-IS accepts a message addressed to a whitelisted call
  #   2. the server routes it back to this gateway    ([ig>tx])
  #   3. the gateway transmits it                     ([0L])
  #   4. the addressee receives it and acknowledges   (ack heard on RF)
  #
  # Step 4 is the only one that means delivery. Steps 2 and 3 are Direwolf
  # reporting its own intentions.

  if [[ -z "$target" ]]; then
    echo "Usage: $0 selftest [config-file] <CALL-SSID>" >&2
    echo "  or set SELFTEST_TO in igate.conf." >&2
    echo >&2
    echo "The target must be a station that will acknowledge an APRS message —" >&2
    echo "a handheld of your own that is switched on and in range. It must also" >&2
    echo "match the whitelist, or the gateway will correctly refuse to transmit" >&2
    echo "to it and the test will fail at step 3 for the right reason." >&2
    exit 1
  fi
  require IGSERVER
  require IGLOGIN_CALL
  require IGLOGIN_PASSCODE
  if [[ -z "$from" ]]; then
    echo "SELFTEST_FROM is empty and IGLOGIN_CALL is unset; nothing to send as." >&2
    exit 1
  fi
  # Direwolf suppresses packets it originated itself, to break loops. A test
  # sent as MYCALL would be dropped before it ever reached the transmitter,
  # and would look exactly like a broken radio.
  if [[ "${from^^}" == "${CFG[MYCALL]^^}" ]]; then
    echo "SELFTEST_FROM (${from}) must differ from MYCALL (${CFG[MYCALL]})." >&2
    echo "  Direwolf drops packets it originated, to break loops, so the test" >&2
    echo "  would never reach the transmitter. Use another of your own SSIDs." >&2
    exit 1
  fi
  if [[ "${from^^}" == "${CFG[IGLOGIN_CALL]^^}" ]]; then
    echo "SELFTEST_FROM (${from}) must differ from IGLOGIN_CALL (${CFG[IGLOGIN_CALL]})." >&2
    echo "  An APRS-IS server does not send a client a packet whose source" >&2
    echo "  callsign is that client's own login. The message would be accepted," >&2
    echo "  distributed to the rest of the network, and never routed back here —" >&2
    echo "  which presents as a broken IGFILTER and is not. Use an SSID of your" >&2
    echo "  call, such as ${CFG[IGLOGIN_CALL]}-15; the passcode is the same." >&2
    exit 1
  fi
  _gather_state
  if [[ "$STATE_RUNNING" != "true" ]]; then
    echo "iGate is not running — start it first (${MODE})." >&2
    exit 1
  fi

  local msgid; msgid="$(printf '%02d' $(( (RANDOM % 89) + 10 )) )"
  local text="selftest ${msgid}"
  echo "Self-test: ${from} -> ${target}, message {${msgid}}"
  echo "  via ${CFG[IGSERVER]}:${CFG[IGSERVER_PORT]:-14580}, logging in as ${from}"
  echo

  if ! SELFTEST_SERVER="${CFG[IGSERVER]}" \
       SELFTEST_PORT="${CFG[IGSERVER_PORT]:-14580}" \
       SELFTEST_LOGIN="$from" \
       SELFTEST_PASS="${CFG[IGLOGIN_PASSCODE]}" \
       SELFTEST_FROM="$from" SELFTEST_TO="$target" \
       SELFTEST_TEXT="$text" SELFTEST_ID="$msgid" \
       python3 "${SCRIPT_DIR}/selftest_inject.py"; then
    echo
    echo "FAIL at step 1: the message was not accepted by APRS-IS."
    echo "  Nothing was transmitted. This is a network or passcode problem,"
    echo "  not a radio one."
    exit 1
  fi
  echo "  step 1 OK: APRS-IS accepted it"

  # --- watch the gateway's own log for the rest -------------------------
  local deadline=$(( SECONDS + timeout ))
  # Once the echo has satisfied step 4 there is nothing left to wait the full
  # timeout for. An acknowledgement is still worth a few more seconds — a
  # handheld that is awake answers in about that — but with the addressee off,
  # which is the normal case here, waiting out the whole 120 s bought nothing
  # and made every unattended run look like it had hung.
  local grace=15 echo_deadline=0
  # SELFTEST_TIMEOUT stays the hard ceiling, but once the frame has gone out
  # there is only one thing left that can arrive late, and it arrives fast.
  # Measured here: the echo lands 1.5-3 s behind the transmission, and the two
  # acknowledgements in the October log came 9 s and 6 s after step 3. Sitting
  # out the remaining two minutes for a radio that is switched off is what made
  # an unattended run look hung.
  local ack_wait="${CFG[SELFTEST_ACK_SECS]:-30}" tx_deadline=0
  local saw_igtx=0 saw_tx=0 saw_ack=0 saw_echo=0 echo_by="" log
  while (( SECONDS < deadline )); do
    if (( saw_echo && SECONDS >= echo_deadline )); then
      break
    fi
    if (( saw_tx && tx_deadline && SECONDS >= tx_deadline )); then
      break
    fi
    log="$(_selftest_log 600)"
    if (( ! saw_igtx )) && grep -qF "[ig>tx]" <<<"$log" && grep -qF "$text" <<<"$log"; then
      saw_igtx=1; echo "  step 2 OK: the server routed it back to this gateway"
    fi
    if (( ! saw_tx )) && grep -E "^\[0L[^]]*\]" <<<"$log" | grep -qF "$text"; then
      saw_tx=1; tx_deadline=$(( SECONDS + ack_wait ))
      echo "  step 3 OK: the gateway transmitted it"
    fi
    # This station's own transmission, heard back off a digipeater. It can
    # only have reached our receiver by being repeated, so it proves the
    # frame was radiated — not merely handed to the modem, which is all
    # `[0L]` proves. A digipeated copy arrives 1.5-3 s behind the original.
    if (( ! saw_echo )); then
      local echoed
      # Skips routing aliases, as _selftest_repeats and cmd_reach do. A
      # digipeater consuming a WIDE1-1 hop inserts its own call and marks the
      # ALIAS used, so the asterisk sits on WIDE1 and reporting the starred
      # entry names a routing alias as though it were a station. Seen for real
      # on 2026-11-14, printing "WIDE1 repeated it" and "WIDE2 repeated it".
      # The source must be MYCALL. Other transmitting gateways gate the very
      # same message to RF and this station copies theirs, 34 and 40 s later on
      # 2026-11-14. Those are not echoes of our transmission and they prove
      # nothing about whether our frame was radiated.
      #
      # And the fallback must only fire when a line was actually seen: an
      # earlier version printed it on empty input, which made step 4 pass on
      # every run.
      echoed="$(grep -E "^\[0\.[0-9]+[^]]*\] ${CFG[MYCALL]}>" <<<"$log" \
                | grep -F "$text" | head -1 \
                | python3 -c '
import re, sys
ALIAS = re.compile(r"^(WIDE|TRACE|RELAY|ECHO|GATE|TEMP)[0-9]*(-[0-9]+)?$", re.I)
seen = False
for line in sys.stdin:
    seen = True
    head = line.split("]", 1)[-1].strip().split(":", 1)[0]
    for hop in head.split(",")[1:]:
        call = hop.strip().rstrip("*")
        if call and not ALIAS.match(call):
            print(call); sys.exit(0)
if seen:
    print("a digipeater")
' 2>/dev/null || true)"
      if [[ -n "$echoed" ]]; then
        saw_echo=1; echo_by="$echoed"
        echo_deadline=$(( SECONDS + grace ))
        echo "  step 4 OK: ${echoed} repeated it — the frame was radiated"
      fi
    fi
    # The addressee acknowledges to the sender, over RF, and this station
    # hears it. Stronger than the echo, because it proves delivery to a
    # particular radio rather than only that the transmission went out — so
    # it is still looked for, and still reported when it happens.
    # The boundary is not optional: without it ack36 matches a genuine
    # ack3686 from another conversation and the test reports a delivery that
    # never happened. That is exactly what it did on 2026-11-14.
    if (( ! saw_ack )) && grep -qiE "${target}>.*ack${msgid}([^0-9]|$)" <<<"$log"; then
      saw_ack=1; echo "  step 5 OK: ${target} acknowledged it over RF"
      break
    fi
    sleep 3
  done

  # Recorded before the verdict and never consulted by it.
  _selftest_echo_record "$text" "$msgid"

  # Neither the ack nor an echo of this particular frame. That is the normal
  # case rather than a fault: at the measured 40% repeat rate, three frames in
  # five are heard by nobody who repeats them. So fall back to the question
  # that actually has a useful answer — has ANYTHING of ours been repeated
  # lately? A transmitter that has stopped radiating fails that; one unlucky
  # frame does not.
  local look_back rep_rx rep_tx rep_who=""
  look_back="${CFG[SELFTEST_REPEAT_FRAMES]:-16}"
  if (( saw_tx && ! saw_ack && ! saw_echo )); then
    _selftest_repeats "$look_back"
    rep_rx="$SELFTEST_RX"; rep_tx="$SELFTEST_TX"
    if (( rep_rx > 0 )); then
      rep_who="$SELFTEST_REPEATERS"
      echo "  step 4 OK: no repeat of this frame, but ${rep_rx} repeats heard" \
           "over the last ${rep_tx} beacons"
      [[ -n "$rep_who" ]] && echo "             by ${rep_who}"
    fi
  fi

  echo
  if (( saw_ack )); then
    echo "PASS — a message from the internet reached ${target} and was acknowledged."
    return 0
  fi
  if (( saw_echo )); then
    echo "PASS — a message from the internet was transmitted and ${echo_by}"
    echo "       repeated it. Delivery to ${target} is unproven: that needs an"
    echo "       acknowledgement, and ${target} was not heard from."
    return 0
  fi
  if (( saw_tx )) && [[ -n "${rep_rx:-}" ]] && (( rep_rx > 0 )); then
    echo "PASS — a message from the internet was transmitted, and this station"
    echo "       is being repeated: ${rep_rx} repeats heard over its last"
    echo "       ${rep_tx} beacons. This frame was not among them, which"
    echo "       is the commoner outcome — most transmissions are repeated by"
    echo "       nobody."
    return 0
  fi
  if (( saw_tx )); then
    echo "FAIL at step 4: transmitted, and nothing is repeating this station."
    echo "  The gateway did its part — APRS-IS took the message, routed it back,"
    echo "  and the modem was given the frame. What is missing is any evidence"
    echo "  it reached the air: none of the last ${rep_tx:-0} beacons came"
    echo "  back off a digipeater, and ${target} did not acknowledge."
    echo
    echo "  Check in this order: the radio is powered and on 144.390; the"
    echo "  Digirig cable and PTT (a stuck PTT transmits silence); the antenna"
    echo "  and feedline; then TX_VIA, since a single WIDE1-1 hop can be"
    echo "  consumed by a nearby fill-in digipeater before it travels."
    echo "  ./deploy_igate.sh reach shows the longer history."
  elif (( saw_igtx )); then
    echo "FAIL at step 3: the gateway had the message and did not transmit it."
    echo "  Check the whitelist (${CFG[WHITELIST_CALLS]:-unset}) covers ${target},"
    echo "  and IGTXLIMIT (${CFG[IGTXLIMIT]:-unset}) has not been reached."
  else
    echo "FAIL at step 2: APRS-IS took the message and never sent it back here."
    echo "  First check SELFTEST_FROM (${from}): a server will not route a"
    echo "  packet to a client whose own login matches the packet's source, so"
    echo "  it must differ from IGLOGIN_CALL (${CFG[IGLOGIN_CALL]})."
    echo "  Then check IGFILTER covers ${target} — without it the server"
    echo "  forwards only traffic for stations heard recently on RF."
  fi
  echo
  echo "  Nothing above is inferred: each step is a separate line in the log."
  echo "  ./deploy_igate.sh monitor shows the same events as they happen."
  return 1
}

# Every generation of the log that is still on the card, oldest first. The
# rotated ones are included deliberately: a repeat rate wants more beacons
# than a 30-minute interval produces in the couple of hours the live file
# holds on a busy gateway.
_full_log() {
  if [[ "$MODE" == docker ]]; then
    docker logs "$CONTAINER_NAME" 2>&1 || true
  else
    { [[ -f "${BARE_LOG}.2.gz" ]] && zcat "${BARE_LOG}.2.gz"
      [[ -f "${BARE_LOG}.1.gz" ]] && zcat "${BARE_LOG}.1.gz"
      [[ -f "${BARE_LOG}.1" ]] && cat "${BARE_LOG}.1"
      [[ -f "$BARE_LOG" ]] && cat "$BARE_LOG"; } 2>/dev/null || true
  fi
}

# A used hop is an asterisk IN THE PATH, which is everything before the first
# colon. Anything after it is payload, and a third-party frame's payload
# contains `TCPIP,KD3CCO-10*` — which matches a naive whole-line search for a
# used hop exactly. That produced the gateway's own callsign in a list of
# digipeaters that had repeated it.
#
#   ^\[0\.N\] MYCALL>[^:]*\*[^:]*:    the asterisk is before the first colon
#
# Frame type is the first payload character: `!` a position report (this
# station's beacon), `}` a third-party frame (anything gated from APRS-IS).
# Those are the two that matter here, because the downlink this project exists
# for is the second one and the beacons are what `reach` has always measured.
_RX_REPEAT='^\[0\.[0-9]+[^]]*\] %s>[^:]*\*[^:]*:'
_RX_BEACON='^\[0\.[0-9]+[^]]*\] %s>[^:]*\*[^:]*:!'
_RX_GATED='^\[0\.[0-9]+[^]]*\] %s>[^:]*\*[^:]*:\}'
_TX_ANY='^\[0L[^]]*\] %s>'
_TX_BEACON='^\[0L[^]]*\] %s>[^:]*:!'
_TX_GATED='^\[0L[^]]*\] %s>[^:]*:\}'

# Which digipeaters appear in a set of received frames, most frequent first.
# Reads stdin; skips routing aliases, the same way the rest of this script
# does, and looks only at the path.
_digis_from() {
  sed -E 's/^\[[^]]*\][ ]?//; s/:.*//' | grep -oE ',[A-Z0-9-]+\*' | tr -d ',*' \
    | grep -vE '^(WIDE|TRACE|RELAY|ECHO|GATE|TEMP)[0-9]*(-[0-9]+)?$' \
    | sort | uniq -c | sort -rn
}

# Did anybody repeat this station recently? Prints "<repeats> <transmissions>".
#
# Counted over this station's last N TRANSMISSIONS, not over the last N hours.
# The log carries no per-line timestamps, and a window in hours would anyway
# hold a different number of beacons depending on how busy the channel was.
# N transmissions is also the number the arithmetic wants: at the measured
# repeat rate p, the chance that none of N came back is (1-p)^N, which is what
# sets the false-alarm rate.
#
# At p = 0.40, measured over 482 transmissions in October 2026:
#   N = 8   1.7%    about 36 false alarms a year at six checks a day
#   N = 16  0.028%  about one every three years
#
# A digipeated copy of our own frame can only have reached our receiver by
# being repeated, and it carries the repeater's call with a `*` marking the hop
# used. That is why other people's digipeaters make a witness that is always on
# duty and costs no airtime: the beacons were going out anyway.
# Sets SELFTEST_RX, SELFTEST_TX and SELFTEST_REPEATERS. Call it as a plain
# command, NOT inside $(...): a command substitution is a subshell, so every
# global it assigns is discarded when that subshell exits. It used to print
# the counts and set the repeater list as a global, and the counts arrived
# while the list silently did not.
_selftest_repeats() {  # beacons-back
  # Counted over the last N BEACONS, not the last N transmissions. Beacons are
  # the instrument -- fixed interval, short, repeated about a quarter of the
  # time. Gated messages are the thing being measured and come back far less
  # often (23% against 2.8% on this station, p = 0.008), so counting them as
  # evidence dilutes it.
  #
  # Measured the hard way 2026-10-13: twenty self-tests in forty minutes
  # pushed the beacons out of a sixteen-TRANSMISSION window and the repeat
  # count fell 3, 3, 2, 1 as the window filled with gated frames nobody had
  # repeated. It bottomed out at 1, so nothing failed; at 0 this would have
  # reported "nothing is repeating this station" during a run where the
  # transmitter was demonstrably fine. A burst of gated traffic must not be
  # able to starve the window of the only frames that reliably come back.
  local want="${1:-16}" mine="${CFG[MYCALL]:-}" log start window
  SELFTEST_RX=0; SELFTEST_TX=0; SELFTEST_REPEATERS=""
  [[ -z "$mine" ]] && return
  log="$(_full_log)"
  [[ -z "$log" ]] && return
  # Where our Nth-from-last transmission is, so the window holds exactly that
  # many of them however much other traffic is interleaved.
  start="$(grep -nE "$(printf "$_TX_BEACON" "$mine")" <<<"$log" | tail -n "$want" \
           | head -1 | cut -d: -f1)"
  [[ -z "$start" ]] && return
  window="$(tail -n +"$start" <<<"$log")"
  SELFTEST_TX="$(grep -cE "$(printf "$_TX_BEACON" "$mine")" <<<"$window" || true)"
  SELFTEST_RX="$(grep -cE "$(printf "$_RX_BEACON" "$mine")" <<<"$window" || true)"
  # Attribution skips routing aliases, the same way cmd_reach does. A
  # digipeater that consumes a WIDE1-1 hop may insert its own callsign and mark
  # the ALIAS used, so the asterisk is on `WIDE1` and the station is elsewhere
  # in the path. The first version of this printed "by WIDE1(7)" — naming a
  # routing alias as though it were a station, which is the identical mistake
  # cmd_reach documents having made and fixed.
  #
  # A frame whose path carries no real callsign at all was still repeated by
  # somebody; it is counted as unattributed rather than dropped, because
  # dropping it would under-report repeats that did happen.
  SELFTEST_REPEATERS="$(grep -E "$(printf "$_RX_BEACON" "$mine")" <<<"$window" \
    | sed -E 's/^\[[^]]*\][ ]?//; s/:.*//' | python3 -c '
import re, sys, collections
ALIAS = re.compile(r"^(WIDE|TRACE|RELAY|ECHO|GATE|TEMP)[0-9]*(-[0-9]+)?$", re.I)
seen = collections.Counter()
for line in sys.stdin:
    head = line.split("]", 1)[-1].strip().split(":", 1)[0]
    for hop in head.split(",")[1:]:
        call = hop.strip().rstrip("*")
        if call and not ALIAS.match(call):
            seen[call] += 1
            break
    else:
        seen["unattributed"] += 1
print(" ".join("%s(%d)" % kv for kv in seen.most_common()))
' 2>/dev/null)"
}

# Which digipeaters appear in the repeats, most frequent first. Naming them is
# what makes the result checkable.
#
# Set by _selftest_repeats rather than read again: reading every generation of
# the log means zcat over a couple of megabytes, and on a 512 MB Pi doing that
# twice for one verdict is seconds of a self-test spent re-reading a file it
# had already read.
SELFTEST_REPEATERS=""
SELFTEST_RX=0
SELFTEST_TX=0

cmd_reach() {
  load_and_resolve "${1:-}"
  local mine="${CFG[MYCALL]}"

  # --- why this reads history rather than transmitting ------------------
  #
  # "Does a digipeater repeat this station" cannot be answered from aprs.fi.
  # A digipeated copy carries the same source and payload as the direct one,
  # APRS-IS discards duplicates, and a neighbor hearing the direct
  # transmission gates it first — so the repeat is dropped before it is ever
  # visible there, whatever the digipeater did.
  #
  # The station's own receiver has no such problem: a repeat of its own beacon
  # arrives over the air like any other frame, carrying the callsign of
  # whatever repeated it and a `*` marking the hop as used. Every beacon
  # already sent is a measurement that was taken and not read.

  # Not _selftest_log: that reads the last 2000 lines, which on a busy gateway
  # is a couple of hours however long you wait — and a repeat rate wants more
  # beacons than a 30-minute interval produces in two hours. The rotated
  # generations are on disk (8M, two kept, compressed), so read those too and
  # measure over as much history as the card holds.
  local log tx rx
  log="$(_full_log)"
  if [[ -z "$log" ]]; then
    echo "No log to read yet." >&2
    exit 1
  fi

  # Transmitted by this station: Direwolf's own transmit line.
  tx="$(grep -cE "$(printf "$_TX_ANY" "$mine")" <<<"$log" || true)"
  # Heard back, with a digipeater's call marked used IN THE PATH. A frame from
  # MYCALL arriving on the radio can only have got there by being repeated.
  rx="$(grep -cE "$(printf "$_RX_REPEAT" "$mine")" <<<"$log" || true)"

  # Split by frame type. The beacons are what this has always measured; the
  # gated messages are the downlink the project exists for, and they are a
  # separate question — a digipeater may be configured to drop third-party
  # traffic, since internet-sourced frames put back on RF are how APRS loops
  # form.
  local tx_b tx_g rx_b rx_g
  tx_b="$(grep -cE "$(printf "$_TX_BEACON" "$mine")" <<<"$log" || true)"
  tx_g="$(grep -cE "$(printf "$_TX_GATED" "$mine")" <<<"$log" || true)"
  rx_b="$(grep -cE "$(printf "$_RX_BEACON" "$mine")" <<<"$log" || true)"
  rx_g="$(grep -cE "$(printf "$_RX_GATED" "$mine")" <<<"$log" || true)"

  # Repeats are LINES, and one frame repeated by two digipeaters is two of
  # them. So the total is a ceiling on how many distinct transmissions came
  # back, never the count itself.
  #
  # The floor is the busiest single path element — callsign OR routing alias.
  # Any one element can appear at most once in a given frame's path, so an
  # element seen in N returning frames means at least N distinct transmissions
  # came back. The busiest is often `WIDE1` rather than a station, because a
  # digipeater that consumes a WIDE1-1 hop may mark the alias used instead of
  # substituting its own call; that makes it useless for attribution and
  # perfectly good for counting, which is all it is used for here.
  #
  # The beacons are byte-identical and APRS carries no sequence number, so the
  # log cannot narrow the range further.
  #
  # Reporting the ratio alone invited reading it as "this fraction of
  # transmissions was repeated", which is the upper bound rather than the
  # measurement.
  # The floor counts EVERY used path element, routing aliases included, and
  # deliberately not through _digis_from. Any one element appears at most once
  # in a given frame's path, so an element seen in N returning frames means at
  # least N distinct transmissions came back — and the busiest is often `WIDE1`
  # rather than a station, because a digipeater consuming a WIDE1-1 hop may
  # mark the alias used instead of substituting its own call. That makes an
  # alias useless for attribution and perfectly good for counting. Excluding
  # aliases here would loosen the bound for no reason.
  local floor
  floor="$(grep -E "$(printf "$_RX_REPEAT" "$mine")" <<<"$log" \
           | sed -E 's/^\[[^]]*\][ ]?//; s/:.*//' | grep -oE ',[A-Z0-9-]+\*' | tr -d ',*' \
           | sort | uniq -c | sort -rn | head -1 | awk '{print $1+0}')"
  floor="${floor:-0}"

  local span; span="$(grep -cE "^\\[0" <<<"$log" || true)"
  echo "Reach, from this station's own receiver (${span} frames of log):"
  echo
  echo "  transmitted by ${mine}:       ${tx}"
  echo "  repeats heard:                ${rx}"
  if (( tx > 0 )); then
    echo "  repeats per transmission:     $(( rx * 100 / tx ))%"
    # The share of transmissions that came back at all, which is the number a
    # reader assumes the line above means. Bounded, not measured.
    echo "  transmissions repeated:       $(( floor * 100 / tx ))% to $(( rx * 100 / tx ))%"
    echo "                                (${floor} to ${rx} of ${tx})"
  fi

  # The split, counts first and the rate second — the rate is the part that
  # misleads when the sample is small, and the gated sample is always small:
  # one self-test every four hours is six a day against the beacon's
  # forty-eight.
  echo
  echo "  By frame type — the downlink is the gated messages, not the beacons:"
  local _rb _rg
  _rb="repeat"; (( rx_b == 1 )) || _rb="repeats"
  _rg="repeat"; (( rx_g == 1 )) || _rg="repeats"
  printf '    %-16s %4s sent  %4s %-8s' "beacons" "$tx_b" "$rx_b" "$_rb"
  (( tx_b > 0 )) && printf '%3d%%' $(( rx_b * 100 / tx_b ))
  echo
  printf '    %-16s %4s sent  %4s %-8s' "gated messages" "$tx_g" "$rx_g" "$_rg"
  (( tx_g > 0 )) && printf '%3d%%' $(( rx_g * 100 / tx_g ))
  echo
  # Refuse to invite a comparison the sample cannot support. Thirty is roughly
  # where 25%-against-near-zero becomes separable; below it the interval on the
  # gated rate covers most of the beacon rate and the two numbers say nothing
  # about each other. This project has already published one retraction from
  # concluding a change from a small sample.
  if (( tx_g < 30 )); then
    echo
    echo "    Too few gated messages (${tx_g}) to compare those two rates."
    echo "    At six self-tests a day, about a week gives a sample that can"
    echo "    separate 'third-party frames get filtered' from ordinary luck."
  fi
  echo

  if (( rx > 0 )); then
    echo "Heard directly by:"
    # Attribution is not "whatever carries the asterisk". A digipeater that
    # consumes a WIDE1-1 hop inserts its own callsign and marks the ALIAS used,
    # so `W3YA-1,WIDE1*` was repeated by W3YA-1 — reporting `WIDE1` names a
    # routing alias as though it were a station, which the first version did.
    # What matters for reach is the FIRST real callsign in the path: that is
    # the station that heard this one off the air. Anything after it heard the
    # repeat, not us.
    #
    # Later hops are counted separately rather than discarded. With a
    # single-slot TX_VIA there can never be one, so that section stays empty
    # and says nothing. With a two-slot path it is the whole question: whether
    # the second hop is reaching a digipeater the first one did not, or is
    # buying a second transmission of the same footprint.
    grep -E "^\[0\.[0-9]+[^]]*\] ${mine}>" <<<"$log" | grep '\*' \
      | python3 -c '
import re, sys, collections
ALIAS = re.compile(r"^(WIDE|TRACE|RELAY|ECHO|GATE|TEMP)[0-9]*(-[0-9]+)?$", re.I)
first = collections.Counter()
later = collections.Counter()
pairs = collections.Counter()
for line in sys.stdin:
    body = line.split("]", 1)[-1].strip()
    head = body.split(":", 1)[0]
    real = []
    for hop in head.split(",")[1:]:
        call = hop.strip().rstrip("*")
        if not call or ALIAS.match(call):
            continue
        real.append(call)
    if not real:
        continue
    first[real[0]] += 1
    for call in real[1:]:
        later[call] += 1
    if len(real) > 1:
        pairs[" then ".join(real[:2])] += 1
for call, n in first.most_common():
    print(f"  {call:<12} {n}")
if later:
    print()
    print("Relayed onward by, on a second hop:")
    for call, n in later.most_common():
        print(f"  {call:<12} {n}")
    print()
    print("Chains:")
    for chain, n in pairs.most_common():
        print(f"  {chain}   {n}")
'
  else
    echo "Nothing has repeated this station's transmissions."
    echo
    echo "  TX_VIA is currently: ${CFG[TX_VIA]:-direct, no digipeater}"
    if [[ "${CFG[TX_VIA]:-}" == WIDE1-1 ]]; then
      echo "  WIDE1-1 asks for one hop and names fill-in digipeaters as the"
      echo "  intended responders. The first station to answer consumes it, and"
      echo "  a wide-area digipeater that hears the repeat can do nothing with"
      echo "  it. WIDE2-1 asks the same single hop of the wide-area digis only,"
      echo "  which fill-ins ignore."
    fi
  fi
  echo
  echo "This reads only what was already logged — nothing was transmitted."
}

cmd_uninstall() {
  load_and_resolve "${1:-}"
  # The Raspberry Pi image installs systemd units that this script did not
  # create and will not remove; without saying so, an uninstall looks complete
  # while the gateway still starts itself at the next boot.
  if [[ -f /etc/systemd/system/aprs-igate.service ]]; then
    echo "Note: systemd units from the Pi image are present and are NOT removed here." >&2
    echo "  To stop it starting at boot as well:" >&2
    echo "    sudo systemctl disable --now aprs-igate igate-web igate-firstboot \\" >&2
    echo "      igate-logrotate.timer igate-watchdog.timer" >&2
    echo >&2
  fi
  web_down
  if [[ "$MODE" == docker ]]; then
    require_docker
    is_running && docker stop "$CONTAINER_NAME" >/dev/null
    container_exists && docker rm "$CONTAINER_NAME" >/dev/null
    if image_exists; then
      docker rmi "$IMAGE_NAME" >/dev/null
      echo "Removed image ${IMAGE_NAME}."
    fi
    _clear_run_dir
    echo "Uninstalled (docker mode) — back to a freshly-cloned state."
    echo "(The fedora:43 base layers stay in Docker's cache; harmless, and reused if you rebuild.)"
  else
    bare_stop
    _clear_run_dir
    if rpm -q direwolf >/dev/null 2>&1; then
      echo "Removing the direwolf package (installed specifically for this project)..."
      sudo dnf remove -y direwolf
    fi
    echo
    echo "Left hamlib and alsa-utils installed: they're general-purpose packages"
    echo "likely used by other ham radio software on this machine (e.g. WSJT-X"
    echo "depends on hamlib for CAT control). Remove them yourself only if you're"
    echo "sure nothing else on this machine needs them:"
    echo "  sudo dnf remove hamlib alsa-utils"
    echo
    echo "Uninstalled (bare-metal mode)."
  fi
}

# Wrapped in a function and invoked on the final line so bash parses the whole
# script before executing any of it. Bash otherwise reads a script incrementally
# by byte offset: editing this file while a long-running subcommand (monitor,
# logs) is active would shift those offsets and make the running shell resume
# mid-construct, producing a spurious syntax error.
main() {
  case "${1:-}" in
    config) cmd_config "${2:-}" ;;
    build) cmd_build "${2:-}" ;;
    up) cmd_up "${2:-}" ;;
    down) cmd_down "${2:-}" ;;
    restart) cmd_down "${2:-}"; cmd_up "${2:-}" ;;
    status) cmd_status "${2:-}" ;;
    logs) cmd_logs "${2:-}" ;;
    monitor) cmd_monitor "${2:-}" ;;
    audio) cmd_audio "${2:-}" ;;
    selftest) cmd_selftest "${2:-}" "${3:-}" ;;
    reach) cmd_reach "${2:-}" ;;
    is-running) cmd_is_running "${2:-}" ;;
    watchdog) cmd_watchdog "${2:-}" ;;
    uninstall) cmd_uninstall "${2:-}" ;;
    *)
      echo "Usage: $0 {config|build|up|down|restart|status|logs|monitor|audio|selftest|reach|is-running|watchdog|uninstall} [config-file]" >&2
      exit 1
      ;;
  esac
}

main "$@"

