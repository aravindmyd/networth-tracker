# Shared operational alert hook for host backup/restore scripts (POSIX sh, sourceable).
# Reads WT_ALERT_WEBHOOK_URL / WT_ALERT_WEBHOOK_TIMEOUT_SECONDS from the process environment
# first, then the last matching assignment in .env (simple KEY=VALUE parser: optional
# `export `, single/double quotes, unquoted inline ` # comment`, CRLF; no expansion,
# escaping or multi-line values). Never prints the URL. Sends JSON via a private curl config
# file so the URL is not exposed in process arguments. Best-effort; never raises/fails callers.

wt_alert_dotenv_value() {
    wt_key=$1
    [ -f .env ] || return 0
    wt_found=0
    wt_value=""
    while IFS= read -r wt_raw_line || [ -n "$wt_raw_line" ]; do
        wt_line=$(printf '%s' "$wt_raw_line" | sed 's/\r$//')
        wt_line=$(printf '%s' "$wt_line" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
        case "$wt_line" in
            ''|\#*) continue ;;
        esac
        case "$wt_line" in
            export[[:space:]]*)
                wt_line=$(printf '%s' "$wt_line" | sed 's/^export[[:space:]][[:space:]]*//')
                ;;
        esac
        case "$wt_line" in
            "$wt_key="*) wt_rest=${wt_line#"$wt_key="} ;;
            *) continue ;;
        esac
        case "$wt_rest" in
            \"*)
                wt_rest=${wt_rest#\"}
                case "$wt_rest" in
                    *\"*) wt_rest=${wt_rest%%\"*} ;;
                    *) wt_rest="" ;;
                esac
                ;;
            \'*)
                wt_rest=${wt_rest#\'}
                case "$wt_rest" in
                    *\'*) wt_rest=${wt_rest%%\'*} ;;
                    *) wt_rest="" ;;
                esac
                ;;
            *)
                wt_rest=$(printf '%s' "$wt_rest" | sed 's/[[:space:]]\{1,\}#.*$//')
                ;;
        esac
        wt_value=$(printf '%s' "$wt_rest" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
        wt_found=1
    done < .env
    if [ "$wt_found" = "1" ]; then
        printf '%s' "$wt_value"
    fi
}

wt_alert_timeout_valid() {
    case "$1" in
        ''|*[!0-9.]*|*.*.*|.) return 1 ;;
    esac
    awk -v value="$1" 'BEGIN { exit !(value + 0 > 0 && value + 0 <= 30) }'
}

wt_alert_url_valid() {
    wt_candidate=$1
    [ -n "$wt_candidate" ] || return 1
    # Prefer Python's ipaddress/urlsplit for full IPv4/IPv6/loopback/metadata handling
    # (URL passed via stdin, never process args). Fallback remains strict without Python.
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$wt_candidate" | python3 -c '
import ipaddress, re, sys
from urllib.parse import urlsplit
raw = sys.stdin.read()
def fail():
    raise SystemExit(1)
if not raw or len(raw) > 2048:
    fail()
if raw != raw.strip() or any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in raw):
    fail()
try:
    parsed = urlsplit(raw)
    host = parsed.hostname
    port = parsed.port
except ValueError:
    fail()
scheme = parsed.scheme.lower()
if scheme not in {"http", "https"} or not parsed.netloc or not host:
    fail()
if "@" in parsed.netloc or parsed.username is not None or parsed.password is not None:
    fail()
if parsed.netloc.endswith(":"):
    fail()
if port is not None and not (1 <= port <= 65535):
    fail()
host = host.lower()
metadata_hosts = {"metadata", "metadata.google.internal", "metadata.azure.com", "instance-data", "instance-data.ec2.internal"}
metadata_ips = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("fd00:ec2::254"),
}
if "%" in host or host.endswith(".") or host in metadata_hosts:
    fail()
label_re = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
try:
    address = ipaddress.ip_address(host)
except ValueError:
    labels = host.split(".")
    if len(host) > 253 or any(not label_re.fullmatch(label) for label in labels):
        fail()
    if all(re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", label) for label in labels):
        fail()
    loopback = host == "localhost"
else:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        fail()
    if address in metadata_ips or address.is_unspecified or address.is_link_local or address.is_multicast:
        fail()
    if address.is_loopback:
        # Alert URLs allow plain HTTP only for exact loopback hosts (no prefix matching).
        loopback = host in {"localhost", "127.0.0.1", "::1"}
    else:
        if address.is_reserved or getattr(address, "is_site_local", False):
            fail()
        loopback = False
if scheme == "http" and not loopback:
    fail()
' >/dev/null 2>&1
        return $?
    fi

    # Strict POSIX-shell fallback (no Python): exact host parsing (no prefix matching),
    # HTTPS except exact loopback HTTP, no userinfo, canonical dotted-decimal IPv4 only,
    # bracketed IPv6 only ::1 (rejects mapped/link-local/metadata AND public/private IPv6
    # literals; use Python or a hostname for those), same 2048-char URL / 253-char host /
    # 63-char label limits, rejects numeric-obfuscated and trailing-colon empty ports.
    case "$wt_candidate" in
        ''|*[[:space:]]*|*\\*) return 1 ;;
    esac
    [ "${#wt_candidate}" -le 2048 ] || return 1
    case "$wt_candidate" in
        *://*) ;;
        *) return 1 ;;
    esac
    wt_scheme=$(printf '%s' "${wt_candidate%%://*}" | tr 'A-Z' 'a-z')
    case "$wt_scheme" in
        http|https) ;;
        *) return 1 ;;
    esac
    wt_rest=${wt_candidate#*://}
    wt_authority=${wt_rest%%[/?#]*}
    [ -n "$wt_authority" ] || return 1
    case "$wt_authority" in
        *@*) return 1 ;;
    esac
    wt_port=""
    wt_has_port=0
    case "$wt_authority" in
        \[*)
            wt_bracket_host=${wt_authority%%\]*}
            wt_bracket_host=${wt_bracket_host#\[}
            wt_after=${wt_authority#*\]}
            [ "$wt_bracket_host" = "::1" ] || return 1
            case "$wt_after" in
                '') ;;
                :*)
                    wt_has_port=1
                    wt_port=${wt_after#:}
                    [ -n "$wt_port" ] || return 1
                    ;;
                *) return 1 ;;
            esac
            wt_host="::1"
            wt_loopback=1
            ;;
        *\[*|*\]*) return 1 ;;
        *)
            wt_host=${wt_authority%%:*}
            if [ "$wt_host" != "$wt_authority" ]; then
                wt_has_port=1
                wt_port=${wt_authority#*:}
                [ -n "$wt_port" ] || return 1
            fi
            [ -n "$wt_host" ] || return 1
            ;;
    esac
    if [ "$wt_has_port" = "1" ]; then
        case "$wt_port" in
            *[!0-9]*|'') return 1 ;;
        esac
        [ "$wt_port" -ge 1 ] 2>/dev/null && [ "$wt_port" -le 65535 ] || return 1
    fi
    if [ "${wt_loopback:-0}" != "1" ]; then
        wt_host_lc=$(printf '%s' "$wt_host" | tr 'A-Z' 'a-z')
        [ "${#wt_host_lc}" -le 253 ] || return 1
        case "$wt_host_lc" in
            localhost|127.0.0.1)
                wt_loopback=1
                ;;
            metadata|metadata.google.internal|metadata.azure.com|instance-data|instance-data.ec2.internal)
                return 1
                ;;
            [0-9]*.[0-9]*.[0-9]*.[0-9]*)
                if printf '%s' "$wt_host_lc" | grep -Eq '^[0-9]+(\.[0-9]+){3}$'; then
                    # Canonical dotted-decimal IPv4 only (no leading-zero octets, 0-255).
                    printf '%s' "$wt_host_lc" | awk -F. '
                        BEGIN { ok = 0 }
                        NF == 4 {
                            ok = 1
                            for (i = 1; i <= 4; i++) {
                                if ($i !~ /^(0|[1-9][0-9]*)$/ || $i + 0 > 255) ok = 0
                            }
                        }
                        END { exit ok ? 0 : 1 }
                    ' || return 1
                    case "$wt_host_lc" in
                        169.254.*|100.100.100.200|0.0.0.0|224.*|225.*|226.*|227.*|228.*|229.*|23[0-9].*|24[0-9].*|25[0-5].*)
                            return 1
                            ;;
                    esac
                    wt_loopback=0
                else
                    # Digit-leading hostname (e.g. 1.2.3.4.example.com / 1.2.3.4com):
                    # validate as a hostname, rejecting legacy numeric/hex/octal forms.
                    case "$wt_host_lc" in
                        *[!a-z0-9.-]*|.*|*.|*..*) return 1 ;;
                    esac
                    wt_all_numeric=1
                    wt_old_ifs=$IFS
                    IFS=.
                    for wt_label in $wt_host_lc; do
                        if ! printf '%s' "$wt_label" | grep -Eq '^(0x[0-9a-f]+|[0-9]+)$'; then
                            wt_all_numeric=0
                        fi
                        printf '%s' "$wt_label" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$' || {
                            IFS=$wt_old_ifs
                            return 1
                        }
                    done
                    IFS=$wt_old_ifs
                    [ "$wt_all_numeric" = "0" ] || return 1
                    wt_loopback=0
                fi
                ;;
            *[0-9]*)
                # Any all-numeric/hex/octal/short numeric-looking host is rejected.
                case "$wt_host_lc" in
                    *[!a-z0-9.-]*|.*|*.|*..*) return 1 ;;
                esac
                wt_all_numeric=1
                wt_old_ifs=$IFS
                IFS=.
                for wt_label in $wt_host_lc; do
                    if ! printf '%s' "$wt_label" | grep -Eq '^(0x[0-9a-f]+|[0-9]+)$'; then
                        wt_all_numeric=0
                    fi
                    printf '%s' "$wt_label" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$' || {
                        IFS=$wt_old_ifs
                        return 1
                    }
                done
                IFS=$wt_old_ifs
                [ "$wt_all_numeric" = "0" ] || return 1
                wt_loopback=0
                ;;
            *)
                case "$wt_host_lc" in
                    *[!a-z0-9.-]*|.*|*.|*..*) return 1 ;;
                esac
                wt_old_ifs=$IFS
                IFS=.
                for wt_label in $wt_host_lc; do
                    printf '%s' "$wt_label" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$' || {
                        IFS=$wt_old_ifs
                        return 1
                    }
                done
                IFS=$wt_old_ifs
                wt_loopback=0
                ;;
        esac
    fi
    if [ "$wt_scheme" = "http" ] && [ "$wt_loopback" != "1" ]; then
        return 1
    fi
    return 0
}

wt_alert_json_body() {
    wt_source=$1
    wt_event=$2
    wt_summary=$3
    wt_timestamp=$4
    ALERT_SOURCE=$wt_source ALERT_EVENT=$wt_event ALERT_SUMMARY=$wt_summary ALERT_TS=$wt_timestamp \
        awk '
        function esc(s) {
            gsub(/\\/, "\\\\\\\\", s)
            gsub(/"/, "\\\"", s)
            gsub(/\t/, "\\t", s)
            gsub(/\r/, "\\r", s)
            gsub(/\n/, "\\n", s)
            return s
        }
        BEGIN {
            printf "{\"event\":\"wealthtracker.alert\",\"source\":\"%s\",\"alert\":\"%s\",\"summary\":\"%s\",\"environment\":\"script\",\"timestamp\":\"%s\"}", esc(ENVIRON["ALERT_SOURCE"]), esc(ENVIRON["ALERT_EVENT"]), esc(ENVIRON["ALERT_SUMMARY"]), esc(ENVIRON["ALERT_TS"])
        }'
}

wt_alert_send() {
    wt_source=$1
    wt_event=$2
    wt_summary=$3

    if [ -n "${WT_ALERT_WEBHOOK_URL:-}" ]; then
        wt_url=$WT_ALERT_WEBHOOK_URL
    else
        wt_url=$(wt_alert_dotenv_value WT_ALERT_WEBHOOK_URL)
    fi
    [ -n "$wt_url" ] || return 0
    if ! wt_alert_url_valid "$wt_url"; then
        echo "Alert webhook URL is invalid or uses insecure scheme; skipping alert." >&2
        return 0
    fi
    if ! command -v curl >/dev/null 2>&1; then
        echo "Alert webhook skipped: curl is not installed." >&2
        return 0
    fi

    wt_timeout=${WT_ALERT_WEBHOOK_TIMEOUT_SECONDS:-}
    if [ -z "$wt_timeout" ]; then
        wt_timeout=$(wt_alert_dotenv_value WT_ALERT_WEBHOOK_TIMEOUT_SECONDS)
    fi
    if [ -z "$wt_timeout" ]; then
        wt_timeout=5
    fi
    if ! wt_alert_timeout_valid "$wt_timeout"; then
        echo "Invalid WT_ALERT_WEBHOOK_TIMEOUT_SECONDS; using 5." >&2
        wt_timeout=5
    fi

    wt_ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    wt_body=$(wt_alert_json_body "$wt_source" "$wt_event" "$wt_summary" "$wt_ts")
    wt_dir=$(mktemp -d "${TMPDIR:-/tmp}/wealthtracker-alert.XXXXXX") || return 0
    chmod 700 "$wt_dir" 2>/dev/null || true
    wt_cfg="$wt_dir/curl.cfg"
    wt_escaped_url=$(printf '%s' "$wt_url" | sed 's/\\/\\\\/g; s/"/\\"/g')
    printf 'url = "%s"\n' "$wt_escaped_url" > "$wt_cfg"
    chmod 600 "$wt_cfg" 2>/dev/null || true
    if ! printf '%s' "$wt_body" | curl --config "$wt_cfg" --fail --silent --show-error \
        --max-time "$wt_timeout" -H 'Content-Type: application/json' \
        --data-binary @- >/dev/null 2>&1; then
        echo "Alert webhook delivery failed; continuing." >&2
    fi
    rm -rf "$wt_dir"
    return 0
}
