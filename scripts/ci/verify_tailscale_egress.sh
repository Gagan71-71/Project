#!/usr/bin/env bash
# Layered verification of the CI runner -> Tailscale -> Squid egress path.
#
# Every check records: layer, id, expectation, observed codes and a status of
# PASS, FAIL, PROVIDER_UNAVAILABLE or NOT_TESTED. Results go to a JSON file and
# to the GitHub step summary. The proxy URL is read from the environment and is
# never printed (GitHub also masks it because it is a secret). Peer hostnames
# are never printed because this repository's Actions logs are public.
#
# Denials must be Squid ACL denials (HTTP 403 on CONNECT or on a forwarded
# request). A 502/503/000 means Squid *attempted* the destination or was not
# reached, which is not proof that the policy blocks it, so it fails.
#
# Usage: verify_tailscale_egress.sh <mac-tailscale-ip> <proxy-port> <out.json>
# Env:   SYCO_PUBLIC_EGRESS_PROXY (required)
#        GATEWAY_URL (optional) gateway triage URL used to attribute an open 443;
#        by default it is derived from the Mac peer's MagicDNS name.
set -uo pipefail

MAC_IP="${1:?mac tailscale ip}"
PROXY_PORT="${2:?proxy port}"
OUT="${3:?output json path}"
PROXY="${SYCO_PUBLIC_EGRESS_PROXY:-}"
mkdir -p "$(dirname "$OUT")"
RESULTS="$(mktemp)"
: > "$RESULTS"
: > "$RESULTS.identity"

record() { # layer id expectation status detail...
  local layer="$1" id="$2" expect="$3" status="$4"; shift 4
  jq -nc --arg layer "$layer" --arg id "$id" --arg expect "$expect" \
        --arg status "$status" --arg detail "$*" \
        '{layer:$layer,id:$id,expectation:$expect,status:$status,detail:$detail}' >> "$RESULTS"
  printf '%-22s %-34s %s  %s\n' "$status" "$layer/$id" "$expect" "$*"
}

tcp_open() { timeout 6 bash -c "</dev/tcp/$1/$2" 2>/dev/null; }

# curl through the proxy; prints "<connect_code> <http_code> <curl_exit> <squid_error>".
# --noproxy '' forces every request through the proxy even if the environment
# sets NO_PROXY (curl would otherwise go direct and the test would be void).
# The CONNECT/response headers are kept so a Squid ACL denial can be told apart
# from any other 403 by Squid's own X-Squid-Error header.
# Allowed checks retry transport failures up to 3 times; denial checks try once.
probe() { # attempts url [curl args]
  local attempts="$1" url="$2"; shift 2
  local attempt out rc=0 connect=000 code=000 hdr squid_err
  hdr="$(mktemp)"
  for (( attempt = 1; attempt <= attempts; attempt++ )); do
    : > "$hdr"
    out="$(curl --silent --output /dev/null --max-time 30 --connect-timeout 10 \
             --noproxy '' --proxy "$PROXY" --dump-header "$hdr" \
             --write-out '%{http_connect} %{http_code}' "$@" "$url" 2>/dev/null)"
    rc=$?
    connect="${out%% *}"; code="${out##* }"
    if [[ "$connect" == "403" || "$code" == "403" || ( "$rc" -eq 0 && "$code" != "000" ) ]]; then
      break
    fi
    (( attempt < attempts )) && sleep $((attempt * 3))
  done
  squid_err="$(tr -d '\r' < "$hdr" | awk -F': ' 'tolower($1)=="x-squid-error"{print $2; exit}' | awk '{print $1}')"
  rm -f "$hdr"
  echo "${connect:-000} ${code:-000} ${rc} ${squid_err:-none}"
}

# ---------------------------------------------------------------- preflight
if [[ -z "$PROXY" ]]; then
  record config proxy_secret_present "SYCO_PUBLIC_EGRESS_PROXY is set" FAIL "secret empty or unavailable to this event"
else
  record config proxy_secret_present "SYCO_PUBLIC_EGRESS_PROXY is set" PASS "value not printed"
  if [[ "$PROXY" == *"@"* ]]; then
    record config proxy_has_no_credentials "proxy URL carries no userinfo" FAIL "userinfo present"
  else
    record config proxy_has_no_credentials "proxy URL carries no userinfo" PASS ""
  fi
  if [[ "$PROXY" == "http://$MAC_IP:$PROXY_PORT" || "$PROXY" == "http://$MAC_IP:$PROXY_PORT/" ]]; then
    record config proxy_targets_mac "proxy secret points at the Mac's Tailscale IP:port" PASS ""
  else
    record config proxy_targets_mac "proxy secret points at the Mac's Tailscale IP:port" FAIL "secret does not equal http://<mac-ip>:<port>"
  fi
fi

# ---------------------------------------------------------------- Tailscale
if command -v tailscale >/dev/null; then
  ts_json="$(tailscale status --json 2>/dev/null || echo '{}')"
  state="$(jq -r '.BackendState // "unknown"' <<<"$ts_json")"
  [[ "$state" == "Running" ]] && s=PASS || s=FAIL
  record tailscale backend_running "tailscaled BackendState=Running" "$s" "state=$state"

  tags="$(jq -r '(.Self.Tags // []) | join(",")' <<<"$ts_json")"
  if [[ ",$tags," == *",tag:ci,"* ]]; then
    record tailscale runner_identity_tag "runner node carries tag:ci" PASS "tags=$tags"
  else
    # Untagged = the auth key is user-owned, so the node acts as the user and
    # the tag:ci ACL rule is not what grants access. Gate per IDENTITY_GATE.
    record tailscale runner_identity_tag "runner node carries tag:ci" FAIL \
      "tags=${tags:-none}: auth key is not a tag:ci key; runner acts as the key owner"
    echo "runner_identity_tag" >> "$RESULTS.identity"
  fi

  online="$(jq -r '.Self.Online // false' <<<"$ts_json")"
  record tailscale runner_online "runner node online in tailnet" "$([[ $online == true ]] && echo PASS || echo FAIL)" ""

  peers="$(jq -r '(.Peer // {}) | length' <<<"$ts_json")"
  # The Mac's MagicDNS name as the tailnet control plane reports it for the
  # peer at MAC_IP. Tailscale Serve presents a certificate for exactly this
  # name, so it is the identity an open 443 must prove. Never printed.
  mac_dns="$(jq -r --arg ip "$MAC_IP" '[(.Peer // {})[] | select((.TailscaleIPs // []) | index($ip)) | .DNSName][0] // "" | rtrimstr(".")' <<<"$ts_json" 2>/dev/null || true)"
  record tailscale visible_peer_count "peer count reported (names withheld: public logs)" PASS "peers=$peers"

  # --until-direct=false: a pong relayed through DERP is real reachability;
  # without it `tailscale ping` exits non-zero when no direct path forms.
  ping_out="$(tailscale ping --until-direct=false --c 3 --timeout 5s "$MAC_IP" 2>&1)"
  if [[ $? -eq 0 ]]; then
    if grep -q "via DERP" <<<"$ping_out"; then path=derp-relay; else path=direct; fi
    record tailscale mac_reachable "tailscale ping to the Mac succeeds" PASS "path=$path"
  else
    record tailscale mac_reachable "tailscale ping to the Mac succeeds" FAIL "no pong"
  fi
else
  record tailscale cli_present "tailscale CLI installed" FAIL "tailscale not found"
fi

# Least privilege: tag:ci may reach Squid (3128) and, by design since
# 2026-12-15, the Tailscale Serve HTTPS edge of the Ollama gateway on 443
# (project-mac-runner-bootstrap.yml; required by ollama-gateway-live-acceptance.yml).
# 443 is still probed. An open 443 is accepted only when verify_gateway_edge.py
# proves it is that authenticated gateway edge (TLS identity for the gateway's
# MagicDNS name, /health service signature, 401 without a token, 404 for an
# unknown path). Any other reachable port fails, including the gateway's own
# loopback port (8766) and raw Ollama (11434), which must never be on the tailnet.
LEAST_PRIV_PORTS=(22 80 443 445 548 3129 5000 5900 7000 8080 8766 11434)
open_extra=()
gateway_edge_status=""
gateway_edge_detail=""
for port in "${LEAST_PRIV_PORTS[@]}"; do
  tcp_open "$MAC_IP" "$port" || continue
  if [[ "$port" == 443 ]]; then
    edge_url="${GATEWAY_URL:-}"
    [[ -z "$edge_url" && -n "${mac_dns:-}" ]] && edge_url="https://$mac_dns/v1/triage"
    edge_json="$(GATEWAY_URL="$edge_url" python3 "$(dirname "$0")/verify_gateway_edge.py" "$MAC_IP" 443 2>/dev/null)"
    gateway_edge_status="$(jq -r '.status // "FAIL"' <<<"$edge_json" 2>/dev/null || echo FAIL)"
    gateway_edge_detail="$(jq -r '.detail // "verifier produced no result"' <<<"$edge_json" 2>/dev/null || echo "verifier produced no result")"
    [[ "$gateway_edge_status" == PASS ]] && continue
  fi
  open_extra+=("$port")
done
probed="$(IFS=,; echo "${LEAST_PRIV_PORTS[*]}")"
if [[ -n "$gateway_edge_status" ]]; then
  record tailscale gateway_https_edge "open 443 is the authenticated gateway Serve edge" "$gateway_edge_status" "$gateway_edge_detail"
else
  record tailscale gateway_https_edge "open 443 is the authenticated gateway Serve edge" NOT_TESTED "443 closed to this runner; nothing to attribute"
fi
if (( ${#open_extra[@]} == 0 )); then
  if [[ "$gateway_edge_status" == PASS ]]; then
    record tailscale acl_least_privilege "only Squid and the verified gateway edge reachable on the Mac" PASS "probed $probed: 443 open and attributed to the gateway edge; all others closed (ACL or no listener)"
  else
    record tailscale acl_least_privilege "only Squid and the verified gateway edge reachable on the Mac" PASS "probed $probed: all closed (ACL or no listener; not proof of ACL scope)"
  fi
else
  record tailscale acl_least_privilege "only Squid and the verified gateway edge reachable on the Mac" FAIL "unexpectedly reachable: ${open_extra[*]}"
fi

# ---------------------------------------------------------------- Squid reachability
if tcp_open "$MAC_IP" "$PROXY_PORT"; then
  record squid proxy_port_reachable "TCP $PROXY_PORT on the Mac accepts the runner" PASS ""
else
  record squid proxy_port_reachable "TCP $PROXY_PORT on the Mac accepts the runner" FAIL "connect failed (Mac asleep, Squid down, or ACL)"
fi

if [[ -n "$PROXY" ]]; then
  # ------------------------------------------------------------ allowed
  allowed() { # id url [curl args]
    local id="$1" url="$2"; shift 2
    read -r c h rc se < <(probe 3 "$url" "$@")
    if [[ "$c" == "200" && "$h" =~ ^[23] ]]; then
      record allow "$id" "tunnel allowed and provider answers" PASS "connect=$c http=$h"
    elif [[ "$c" == "200" ]]; then
      # Squid allowed the tunnel; the provider itself is unhappy (rate limit/outage).
      record allow "$id" "tunnel allowed and provider answers" PROVIDER_UNAVAILABLE "connect=$c http=$h (proxy allowed; provider-side status)"
    elif [[ "$c" == "403" ]]; then
      record allow "$id" "tunnel allowed and provider answers" FAIL "connect=403 squid_error=$se: proxy refused an approved domain"
    else
      record allow "$id" "tunnel allowed and provider answers" FAIL "connect=$c http=$h curl_exit=$rc"
    fi
  }
  allowed openalex      "https://api.openalex.org/works?per-page=1"
  allowed crossref      "https://api.crossref.org/works?rows=1"
  if [[ "${SKIP_SEMANTIC_SCHOLAR_CHECK:-0}" == "1" ]]; then
    record allow semanticscholar "Semantic Scholar connectivity check deferred until API key is available" NOT_TESTED "infrastructure-only smoke; no authenticated provider claim"
  else
    allowed semanticscholar "https://api.semanticscholar.org/graph/v1/paper/search?query=retrieval&limit=1"
  fi
  allowed huggingface_api "https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2"
  # Large-file path: follows the redirect to HF's download CDN, fetches 1 byte.
  allowed huggingface_lfs "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/main/model.safetensors" -L --range 0-0

  # ------------------------------------------------------------ provider routes
  # arXiv and Europe PMC joined the benchmark provider list (PR #153) after the
  # Squid allowlist was set up. Their route is recorded here so a provider the
  # proxy refuses is reported explicitly instead of surfacing later as a vague
  # provider error. Not part of the security gate: a refused research provider
  # weakens coverage, not isolation, and the benchmark records it as SKIPPED.
  provider_route() { # id url [consequence of a refusal]
    local id="$1" url="$2"
    local consequence="${3:-benchmark will record this provider as SKIPPED}"
    read -r c h rc se < <(probe 2 "$url")
    if [[ "$c" == "200" && "$h" =~ ^[23] ]]; then
      record provider_route "$id" "proxy allows the research provider" PASS "connect=$c http=$h"
    elif [[ "$c" == "200" ]]; then
      record provider_route "$id" "proxy allows the research provider" PROVIDER_UNAVAILABLE "connect=$c http=$h (proxy allowed; provider-side status)"
    elif [[ "$c" == "403" ]]; then
      record provider_route "$id" "proxy allows the research provider" FAIL "connect=403 squid_error=$se: not on the Squid allowlist; $consequence"
    else
      record provider_route "$id" "proxy allows the research provider" FAIL "connect=$c http=$h curl_exit=$rc"
    fi
  }
  provider_route arxiv     "https://export.arxiv.org/api/query?search_query=all:retrieval&max_results=1"
  provider_route europepmc "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=retrieval&format=json&pageSize=1"

  # Research-facet providers (datasets, journals, patents, primary sources).
  # Same rule: a refusal is a coverage gap, reported so the facet search's
  # "blocked" status has a named cause. No key is sent; a provider that wants
  # one (PatentsView) answers 401/403 itself, which is recorded as
  # PROVIDER_UNAVAILABLE because the proxy did allow the route.
  facet_refused="facet search will report this provider as blocked"
  provider_route facet_datacite        "https://api.datacite.org/dois?query=retrieval&page%5Bsize%5D=1" "$facet_refused"
  provider_route facet_zenodo          "https://zenodo.org/api/records?q=retrieval&size=1" "$facet_refused"
  provider_route facet_doaj            "https://doaj.org/api/search/journals/retrieval?pageSize=1" "$facet_refused"
  # PatentsView: USPTO paused the PatentSearch API on 2026-03-20 (move to the
  # Open Data Portal) and search.patentsview.org no longer resolves, so there is
  # no route to prove. Recorded as NOT_TESTED, never PASS, until USPTO
  # publishes a replacement endpoint.
  record provider_route facet_patentsview "proxy allows the research provider" NOT_TESTED \
    "provider paused upstream: USPTO paused the PatentSearch API on 2026-03-20; search.patentsview.org no longer resolves"
  # USPTO's official route to its patent data is now the Open Data Portal API,
  # searched by facets/uspto_odp.py (key: USPTO_ODP_API_KEY, header X-API-KEY;
  # see docs/PATENT_DATA_SOURCES.md). No key is sent here: it answers 401/403
  # itself, which is recorded as PROVIDER_UNAVAILABLE: the proxy allowed the
  # route; the provider wants a key.
  provider_route facet_uspto_odp       "https://api.uspto.gov/api/v1/patent/applications/search?q=sensor&limit=1" "$facet_refused"
  provider_route facet_federalregister "https://www.federalregister.gov/api/v1/documents.json?per_page=1" "$facet_refused"
  provider_route facet_clinicaltrials  "https://clinicaltrials.gov/api/v2/studies?pageSize=1" "$facet_refused"
  provider_route facet_courtlistener   "https://www.courtlistener.com/api/rest/v4/search/?q=retrieval" "$facet_refused"

  # ------------------------------------------------------------ denied
  denied() { # id expectation url [curl args]
    local id="$1" expect="$2" url="$3"; shift 3
    read -r c h rc se < <(probe 1 "$url" "$@")
    if [[ ( "$c" == "403" || ( "$url" == http://* && "$h" == "403" ) ) && "$se" == ERR_ACCESS_DENIED ]]; then
      record deny "$id" "$expect" PASS "connect=$c http=$h squid_error=$se"
    elif [[ "$c" == "403" || ( "$url" == http://* && "$h" == "403" ) ]]; then
      record deny "$id" "$expect" FAIL "connect=$c http=$h squid_error=$se: 403 not attributable to a Squid ACL"
    elif [[ "$c" == "200" || ( "$url" == http://* && "$h" =~ ^[1-4] ) ]]; then
      record deny "$id" "$expect" FAIL "connect=$c http=$h: destination was reachable through the proxy"
    else
      record deny "$id" "$expect" FAIL "connect=$c http=$h curl_exit=$rc squid_error=$se: not an explicit ACL denial"
    fi
  }
  denied unapproved_domain_https   "example.com HTTPS -> 403"            "https://example.com/"
  denied unapproved_domain_http    "example.com plain HTTP -> 403"       "http://example.com/"
  denied suffix_confusion          "allowlisted name as subdomain -> 403" "https://api.openalex.org.example.com/"
  denied lookalike_domain          "lookalike domain -> 403"             "https://evilopenalex.org/"
  denied private_10                "10.0.0.0/8 -> 403"                   "https://10.0.0.1/"
  denied private_172               "172.16.0.0/12 -> 403"                "https://172.16.0.1/"
  denied private_192               "192.168.0.0/16 -> 403"               "https://192.168.1.1/"
  denied loopback_v4               "127.0.0.1 -> 403"                    "https://127.0.0.1/"
  denied loopback_v6               "::1 -> 403"                          "https://[::1]/"
  denied proxy_self_loop           "proxy to its own port -> 403"        "http://127.0.0.1:$PROXY_PORT/"
  denied cgnat_tailnet             "tailnet 100.64/10 -> 403"            "http://$MAC_IP/"
  denied link_local_metadata_http  "169.254.169.254 HTTP -> 403"         "http://169.254.169.254/latest/meta-data/"
  denied link_local_metadata_https "169.254.169.254 CONNECT -> 403"      "https://169.254.169.254/"
  denied link_local_v6             "fe80::/10 -> 403"                    "https://[fe80::1]/"
  denied approved_host_bad_port    "approved host, CONNECT :8443 -> 403" "https://api.openalex.org:8443/"
  denied approved_host_port_80_tls "approved host, CONNECT :80 -> 403"   "https://api.openalex.org:80/"
  denied approved_host_smtp        "approved host, HTTP :25 -> 403"      "http://api.openalex.org:25/"
fi

record squid public_open_proxy_exposure "Squid not reachable from the public internet" NOT_TESTED \
  "cannot be tested from inside the tailnet; check on the Mac that 3128 listens only on the Tailscale address"
record squid dns_rebinding_allowlisted_name "allowlisted name resolving to a private IP is refused" NOT_TESTED \
  "needs a controlled allowlisted name; covered by the private-IP denials above only for literal IPs"

# ---------------------------------------------------------------- summary
jq -s '{generated_at: (now|todate), mac_tailscale_ip: "'"$MAC_IP"'", proxy_port: '"$PROXY_PORT"',
        proxy_value_exposed: false, checks: .,
        counts: (group_by(.status) | map({key: .[0].status, value: length}) | from_entries)}' \
   "$RESULTS" > "$OUT"

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### Egress verification"
    echo
    echo "| Status | Layer | Check | Expectation | Detail |"
    echo "|---|---|---|---|---|"
    jq -r '.checks[] | "| \(.status) | \(.layer) | \(.id) | \(.expectation) | \(.detail) |"' "$OUT"
  } >> "$GITHUB_STEP_SUMMARY"
fi

# IDENTITY_GATE=enforce (default) fails on an untagged runner; =warn reports
# it as FAIL with a warning but lets the egress gate decide. Every Squid,
# reachability and allow/deny check is always blocking.
IDENTITY_GATE="${IDENTITY_GATE:-enforce}"
if [[ "$IDENTITY_GATE" == warn ]]; then
  fail_count="$(jq '[.checks[] | select(.status=="FAIL" and .layer!="provider_route" and .id!="runner_identity_tag")] | length' "$OUT")"
  if [[ -s "$RESULTS.identity" ]]; then
    echo "::warning::Runner joined the tailnet without tag:ci. Configure the GitHub OIDC federated identity for tag:ci and keep TAILNET_IDENTITY_GATE=enforce."
  fi
else
  fail_count="$(jq '[.checks[] | select(.status=="FAIL" and .layer!="provider_route")] | length' "$OUT")"
fi
route_fail="$(jq -r '[.checks[] | select(.layer=="provider_route" and .status=="FAIL") | .id] | join(",")' "$OUT")"
if [[ -n "$route_fail" ]]; then
  echo "::warning::Research provider route(s) refused or unreachable through Squid: $route_fail. Not a security failure and not part of the gate; the benchmark records refused scholarly providers as SKIPPED and the facet search reports refused facet providers as blocked."
fi
echo "Egress verification: $(jq -c .counts "$OUT") identity_gate=$IDENTITY_GATE"
if (( fail_count > 0 )); then
  echo "::error::Egress verification failed ($fail_count check(s)). The benchmark will not run."
  exit 1
fi
