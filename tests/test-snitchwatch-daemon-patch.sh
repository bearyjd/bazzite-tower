#!/usr/bin/env bash
# Apply the pinned downstream OpenSnitch patch to its pinned upstream commit and
# run the patch's Go tests (with -race) and its C harness tests in throwaway
# containers. -race covers Go code; the C harness binaries are built by the
# tests themselves without a sanitizer.
#
# The daemon factory (build_files/firewall/snitchwatch-system-daemon-build.sh)
# builds the patched daemon but never runs its tests: the October 6 reader-exit
# stall shipped in a reviewed patch and was caught only by the VM cold-boot gate.
# See .agent_native/agent_roadmap.md item 7.
#
# Two phases, both from the pins' builderImage digest:
#   prepare  (network)       fetch the pinned, signature-verified Koji toolchain
#                            RPMs (snitchwatch-system-toolchain.sh fetch) plus
#                            the live dependency RPMs, refuse toolchain drift,
#                            fetch + verify upstream, apply the patch through the
#                            factory's own check-source gates, generate the gRPC
#                            protocol, download Go modules.
#   test     (--network=none) install the same RPM files offline, re-check the
#                            toolchain, then gofmt/vet/test with GOPROXY=off.
#
# Exit status: 0 pass; 3 toolchain drift (the Fedora builder moved away from
# the reviewed pins, not a test failure); any other non-zero is a failure.
set -euo pipefail

FACTORY_FILES=(snitchwatch-system-daemon-pins.json snitchwatch-system-daemon-shutdown.patch
    snitchwatch-system-daemon-stage.py)
TEST_FILES=(snitchwatch-system-daemon-test-pins.py snitchwatch-system-daemon-test-pins.json
    snitchwatch-system-daemon-tests.patch)
# Pinned names come from toolchainRpms (Koji, verified by the helper); the rest
# are live. Together they must cover the factory's dnf list (checked in host).
TOOLCHAIN_RPMS=(golang libnetfilter_queue-devel libnfnetlink-devel pkgconf-pkg-config
    protobuf-compiler git gcc python3 binutils coreutils diffutils findutils)
# Upstream b404c4c's entire ui test suite. On the pristine commit these fail
# under -race too (data races in upstream ui code; TestClientDefaultConfig
# intermittently, verified 2026-10-07), so they are skipped only in the -race
# pass and still run in the plain pass, each in its own process (see run_tests).
UPSTREAM_UI_CONFIG_TESTS='TestClientDefaultConfig|TestClientInvalidProcMon|TestClientReloadingConfig'
UPSTREAM_UI_RACE_FAILURES="^($UPSTREAM_UI_CONFIG_TESTS)\$"
# Upstream rule test that loads a blocklist directory against a 5 s deadline;
# it times out under -race when the host is loaded (passes 5/5 when idle).
# It still runs in the plain go test pass below.
UPSTREAM_RULE_RACE_FLAKES='^TestNewOperatorListsSimple$'
# Upstream procmon tests that build their own EventsStore: NewEventsStore()
# writes the package ticker that monitorEventsCache reads, a data race on the
# pristine commit too (each fails alone under -race, verified 2026-10-31).
# They still run in the plain go test pass below.
UPSTREAM_PROCMON_RACE_FAILURES='^(TestCacheEvents|TestCacheEvents2|TestCacheEventsUpdate|TestCacheEventsDeleteOldItems)$'
# Upstream a1353848 netfilter tests that create NFQUEUE handles: they need
# CAP_NET_ADMIN, which this harness drops on purpose (so the patch's
# queue-permission test runs instead of skipping). On the pristine commit they
# fail the same way without it ("unbinding existing q handler ... operation not
# permitted", verified 2026-11-15). Skipped in every pass; the patch's own
# netfilter tests and the unprivileged upstream ones still run.
UPSTREAM_NETFILTER_PRIVILEGED='^(TestQueueCreation|TestPacketCapture|TestVerdictAccept|TestVerdictDrop|TestVerdictMark|TestMultipleQueues|TestConcurrentPacketHandling|TestProductionRules)$'
# Upstream vet findings in the root and ui packages (an unbuffered
# signal.Notify channel; protobuf messages copied by value; unkeyed protobuf
# literals). Every other analyzer still runs on the patched packages.
UPSTREAM_VET_FINDINGS=(-sigchanyzer=false -copylocks=false -composites=false)

work=     # host-side scratch dir; global so the EXIT trap can still see it
names=()  # host-side container names, removed by the EXIT trap

in_container() {
    [[ -e /run/.containerenv || -e /.dockerenv ]] && [[ ! -e /run/.toolboxenv && ! -e /run/host ]] || {
        echo "$1 must run inside a throwaway container" >&2
        exit 1
    }
}

# Network steps only: a transient registry or proxy error must not read as a
# test failure.
retry() {
    local attempt
    for attempt in 1 2 3; do
        "$@" && return 0
        echo "attempt $attempt failed: $*" >&2
        sleep $((attempt * 10))
    done
    return 1
}

pin() {
    python3 - /work/factory/snitchwatch-system-daemon-pins.json "$@" <<'PY'
import json, sys
pins = json.load(open(sys.argv[1]))
for key in sys.argv[2:]:
    print(pins[key])
PY
}

install_toolchain() {
    # Local files skip OpenPGP checks by default; the builder image already
    # trusts the Fedora key, so check them as a repository install would.
    dnf -y --setopt=install_weak_deps=False --setopt=localpkg_gpgcheck=True --disablerepo='*' install /work/rpms/*.rpm
    local go_version protoc_version nfq_version want_go want_protoc want_nfq
    # Resolved before the comparison so a pins error fails here, not as drift.
    want_go=$(pin goVersion)
    want_protoc=$(pin protocVersion)
    want_nfq=$(pin libnetfilterQueueVersion)
    go_version=$(go version)
    protoc_version=$(protoc --version)
    nfq_version=$(pkg-config --modversion libnetfilter_queue)
    if [[ "$go_version" != "$want_go" || "$protoc_version" != "$want_protoc" || "$nfq_version" != "$want_nfq" ]]; then
        printf 'TOOLCHAIN DRIFT (not a test failure): %s | %s | libnetfilter_queue %s\n' \
            "$go_version" "$protoc_version" "$nfq_version" >&2
        exit 3
    fi
}

prepare() {
    in_container prepare
    # Live dependencies the base image lacks. dnf5 --resolve also fetches the
    # live copies of the pinned names; those are discarded so only the verified
    # pinned files reach /work/rpms. --arch keeps i686 multilib out.
    mkdir -p /work/live
    retry timeout 300 dnf -y --setopt=install_weak_deps=False download --resolve --arch=x86_64 --arch=noarch \
        --destdir=/work/live "${TOOLCHAIN_RPMS[@]}"
    local pinned_names rpm
    # The helper and the pin reader need python3, which the builder image lacks.
    # Installed only after the dependency download above, so the downloaded set
    # still contains everything the offline phase needs.
    retry timeout 300 dnf -y --setopt=install_weak_deps=False install python3
    # The reviewed toolchain: exact Fedora-signed Koji RPMs, verified by the
    # same helper the image build uses, left in /work/rpms.
    retry bash /work/factory/snitchwatch-system-toolchain.sh fetch /work/factory/snitchwatch-system-daemon-pins.json /work
    pinned_names=$(python3 - /work/factory/snitchwatch-system-daemon-pins.json <<'PY'
import json, sys
for r in json.load(open(sys.argv[1]))['toolchainRpms']:
    print(r['name'])
PY
)
    for rpm in /work/live/*.rpm; do
        grep -qxF -- "$(rpm -qp --qf '%{NAME}' "$rpm")" <<< "$pinned_names" || cp -- "$rpm" /work/rpms/
    done
    install_toolchain
    local pins=/work/factory/snitchwatch-system-daemon-pins.json
    local patch=/work/factory/snitchwatch-system-daemon-shutdown.patch
    local stage=/work/factory/snitchwatch-system-daemon-stage.py
    local test_patch=/work/factory/snitchwatch-system-daemon-tests.patch
    local combined_pins=/work/combined-pins.json
    local src=/work/src repository commit tree
    repository=$(pin sourceRepository)
    commit=$(pin sourceCommit)
    tree=$(pin sourceTree)
    unset GOFLAGS GOWORK GOOS GOARCH GOEXPERIMENT
    export GOENV=off GOWORK=off GOTOOLCHAIN=local CGO_ENABLED=1
    export GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org
    export GOMODCACHE=/work/gomod GOBIN=/work/tools GOCACHE=/tmp/go-cache
    mkdir -p "$GOBIN"
    while IFS=$'\t' read -r module version package expected; do
        retry go mod download "$module@$version"
        go mod download -json "$module@$version" > /tmp/tool-download.json
        python3 - /tmp/tool-download.json "$module" "$version" "$expected" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
if (p.get('Path'), p.get('Version'), p.get('Sum')) != tuple(sys.argv[2:]):
    raise SystemExit('Go tool module checksum mismatch')
PY
        retry go install "$package@$version"
    done < <(python3 - "$pins" <<'PY'
import json, sys
for p in json.load(open(sys.argv[1]))['tools'].values():
    print('\t'.join(p[k] for k in ('module', 'version', 'package', 'sum')))
PY
)
    git init -q "$src"
    git -C "$src" remote add origin "$repository"
    retry git -C "$src" fetch -q --depth=1 origin "$commit"
    git -C "$src" checkout -q --detach FETCH_HEAD
    [[ "$(git -C "$src" rev-parse HEAD)" == "$commit" && "$(git -C "$src" rev-parse 'HEAD^{tree}')" == "$tree" ]] || {
        echo 'upstream commit/tree does not match the pins' >&2
        exit 1
    }
    python3 "$stage" check-source --pins "$pins" --source "$src" --patch "$patch"
    git -C "$src" apply --check "$patch"
    git -C "$src" apply "$patch"
    mkdir -p "$src/daemon/ui/protocol"
    (cd "$src/proto" && PATH="$GOBIN:$PATH" protoc -I. ui.proto --go_out=../daemon/ui/protocol/ \
        --go-grpc_out=../daemon/ui/protocol/ --go_opt=paths=source_relative --go-grpc_opt=paths=source_relative)
    python3 "$stage" check-source --pins "$pins" --source "$src" --patch "$patch" --patched
    (cd "$src/daemon" && retry go mod download)
    # go mod download may rewrite go.sum; prove go.mod/go.sum still match moduleLocks.
    python3 "$stage" check-source --pins "$pins" --source "$src" --patch "$patch" --patched
    # The image factory verifies just the runtime patch. The test gate adds a
    # disjoint, separately pinned patch and reuses the exact inventory check.
    python3 /work/factory/snitchwatch-system-daemon-test-pins.py \
        "$pins" /work/factory/snitchwatch-system-daemon-test-pins.json "$test_patch" > "$combined_pins"
    git -C "$src" apply --check "$test_patch"
    git -C "$src" apply "$test_patch"
    python3 "$stage" check-source --pins "$combined_pins" --source "$src" --patch "$patch" --patched
    # Patched Go files, relative to daemon/, for the gofmt check (upstream's
    # own files are not all gofmt-clean, so only the patch is held to it).
    python3 - "$combined_pins" > /work/patched-go-files.txt <<'PY'
import json, sys
for name in sorted(json.load(open(sys.argv[1]))['patchedFiles']):
    if name.startswith('daemon/') and name.endswith('.go'):
        print(name.removeprefix('daemon/'))
PY
}

# Every top-level test in the patch's own netfilter test files must report
# "--- PASS" in the -v log <file>: the package "ok" line also prints when
# upstream's TestMain ran only its own tests. Run from /work/src/daemon.
assert_netfilter_tests_ran() {
    local log=$1 file name
    local -a files names=() missing=()
    readarray -t files < <(grep -E '^netfilter/[^/]+_test\.go$' /work/patched-go-files.txt | grep -vxF netfilter/netfilter_test.go)
    for file in "${files[@]}"; do
        readarray -t -O "${#names[@]}" names < <(sed -n 's/^func \(Test[A-Za-z0-9_]*\)(t \*testing\.T).*/\1/p' "$file")
    done
    ((${#names[@]})) || {
        echo 'no patch netfilter tests found' >&2
        exit 1
    }
    for name in "${names[@]}"; do
        grep -q -- "^--- PASS: $name (" "$log" || missing+=("$name")
    done
    ((${#missing[@]} == 0)) || {
        printf 'patch netfilter tests did not PASS (not run, skipped or failed): %s\n' "${missing[*]}" >&2
        exit 1
    }
    echo "== ${#names[@]} patch netfilter tests reported PASS"
}

run_tests() {
    in_container test
    install_toolchain
    export GOENV=off GOWORK=off GOTOOLCHAIN=local CGO_ENABLED=1 GOFLAGS=-mod=readonly
    export GOPROXY=off GOSUMDB=off GOMODCACHE=/work/gomod GOCACHE=/tmp/go-cache
    # The confined blocklist reader refuses FUSE, and the tests fall back to
    # /dev/shm when /tmp is one; fail rather than skip if neither is usable.
    export SNITCHWATCH_REQUIRE_CONFINED_TESTS=1
    # Upstream netfilter TestMain: when `ip netns add` works (root with
    # CAP_SYS_ADMIN, e.g. a privileged VM gate) it runs only its own 12
    # allTests in subprocesses and drops -skip, so the patch's netfilter tests
    # would silently not run. TEST_NATIVE=1 makes it call m.Run() (no test
    # body reads it); assert_netfilter_tests_ran checks they actually ran.
    export TEST_NATIVE=1
    cd /work/src/daemon
    local -a patched_go
    readarray -t patched_go < /work/patched-go-files.txt
    # gofmt with no paths reads stdin and would pass vacuously.
    ((${#patched_go[@]})) || {
        echo 'no patched Go files listed in the pins' >&2
        exit 1
    }
    echo "== gofmt (${#patched_go[@]} patched Go files)"
    local unformatted
    unformatted=$(gofmt -l "${patched_go[@]}")
    [[ -z "$unformatted" ]] || {
        printf 'not gofmt-clean:\n%s\n' "$unformatted" >&2
        exit 1
    }
    echo "== go vet ./netfilter ./firewall/nftables ./statistics ./netlink; . ./ui ./rule ./procmon without ${UPSTREAM_VET_FINDINGS[*]}"
    go vet ./netfilter ./firewall/nftables ./statistics ./netlink
    go vet "${UPSTREAM_VET_FINDINGS[@]}" . ./ui ./rule ./procmon
    # Upstream's privileged nftables tests skip here (they need PRIVILEGED_TESTS
    # and namespace creation); the patch's own nftables tests run.
    echo "== go test -race -v ./netfilter (skipping privileged upstream netfilter tests: $UPSTREAM_NETFILTER_PRIVILEGED)"
    go test -count=1 -race -v -skip "$UPSTREAM_NETFILTER_PRIVILEGED" ./netfilter > /work/netfilter-race.log 2>&1 || {
        tail -n 60 /work/netfilter-race.log >&2
        exit 1
    }
    tail -n 1 /work/netfilter-race.log
    assert_netfilter_tests_ran /work/netfilter-race.log
    echo "== go test -race (root, firewall/nftables, statistics, netlink)"
    go test -count=1 -race . ./firewall/nftables ./statistics ./netlink
    echo "== go test -race ./procmon (skipping upstream race failures: $UPSTREAM_PROCMON_RACE_FAILURES)"
    go test -count=1 -race -skip "$UPSTREAM_PROCMON_RACE_FAILURES" ./procmon
    echo "== go test -race ./rule (skipping upstream timing flake: $UPSTREAM_RULE_RACE_FLAKES)"
    go test -count=1 -race -skip "$UPSTREAM_RULE_RACE_FLAKES" ./rule
    echo "== go test -race ./ui (skipping upstream race failures: $UPSTREAM_UI_RACE_FAILURES)"
    go test -count=1 -race -skip "$UPSTREAM_UI_RACE_FAILURES" ./ui
    echo "== go test (no -race; not the privileged netfilter ones; the upstream ui config tests run next, one process each)"
    go test -count=1 -skip "$UPSTREAM_NETFILTER_PRIVILEGED|$UPSTREAM_UI_RACE_FAILURES" \
        . ./netfilter ./firewall/nftables ./statistics ./ui ./rule ./netlink ./procmon
    # Each upstream NewClient starts a monitorConfigWorker that never exits
    # and watches the package-level configFile. In one process, every leaked
    # worker reloads at once when a later test writes that file, so
    # firewall.Init runs concurrently; it publishes a typed-nil *Iptables
    # (iptables is absent here) before falling back to nftables, and a
    # concurrent firewall.Stop panics on it (CI run 43721745341). One client
    # per process means one worker and no concurrent reload.
    local name
    for name in ${UPSTREAM_UI_CONFIG_TESTS//|/ }; do
        echo "== go test ./ui -run ^$name\$ (own process)"
        # -run "^name$" prints "ok [no tests to run]" and passes if upstream
        # renames a test, and a SKIP also exits 0: require the PASS line.
        go test -count=1 -v -run "^$name\$" ./ui | tee "/work/ui-$name.log"
        grep -q -- "^--- PASS: $name (" "/work/ui-$name.log" || {
            echo "FAIL: upstream ui test $name did not report PASS (renamed, removed or skipped?)" >&2
            exit 1
        }
    done
    echo "PASS: OpenSnitch patch tests"
}

cleanup() {
    local rc=$?
    if ((${#names[@]})); then
        podman rm -f "${names[@]}" > /dev/null 2>&1 || true
    fi
    if [[ -n "$work" ]]; then
        # Go makes its module cache read-only; restore write access first.
        chmod -R u+w -- "$work" 2> /dev/null || true
        rm -rf -- "$work" || echo "warning: could not remove $work" >&2
    fi
    exit "$rc"
}

host() {
    local repo_root factory image
    repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
    factory="$repo_root/build_files/firewall"
    command -v podman > /dev/null || {
        echo 'podman is required' >&2
        exit 1
    }
    # The pinned Koji RPMs are installed by the toolchain helper; the factory's
    # live dnf extras plus those pinned names must cover TOOLCHAIN_RPMS.
    python3 - "$factory/snitchwatch-system-daemon-build.sh" "$factory/snitchwatch-system-daemon-pins.json" "${TOOLCHAIN_RPMS[@]}" <<'PY'
import json, re, sys
text = open(sys.argv[1]).read()
match = re.search(r'snitchwatch-system-toolchain\.sh" install [^\n]*\\\n([^\n]*)', text)
factory = set(match.group(1).split()) if match else set()
pinned = {r['name'] for r in json.load(open(sys.argv[2]))['toolchainRpms']}
if factory != set(sys.argv[3:]) - pinned:
    raise SystemExit('TOOLCHAIN_RPMS differs from the factory live dnf list: ' + ' '.join(sorted(factory)))
PY
    image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["builderImage"])' \
        "$factory/snitchwatch-system-daemon-pins.json")
    [[ "$image" =~ @sha256:[0-9a-f]{64}$ ]] || {
        echo "builderImage must be pinned by digest: $image" >&2
        exit 1
    }
    trap cleanup EXIT
    work=$(mktemp -d "${TMPDIR:-/tmp}/snitchwatch-daemon-patch.XXXXXX")
    mkdir "$work/factory"
    for name in "${FACTORY_FILES[@]}"; do
        cp "$factory/$name" "$work/factory/$name"
    done
    for name in "${TEST_FILES[@]}"; do
        cp "$repo_root/tests/$name" "$work/factory/$name"
    done
    cp "$factory/snitchwatch-system-toolchain.sh" "$work/factory/snitchwatch-system-toolchain.sh"
    cp "${BASH_SOURCE[0]}" "$work/factory/test-snitchwatch-daemon-patch.sh"
    names=("snitchwatch-daemon-patch-$$-prepare" "snitchwatch-daemon-patch-$$-test")
    # A private copy relabelled with :Z, so SELinux hosts never relabel the repo.
    # Without CAP_NET_ADMIN, the queue-permission test runs instead of skipping.
    local -a opts=(--rm --pull=missing --cap-drop=net_admin -v "$work:/work:Z")
    local -a cmd=("$image" bash /work/factory/test-snitchwatch-daemon-patch.sh)
    podman run "${opts[@]}" --name "${names[0]}" "${cmd[@]}" prepare
    podman run "${opts[@]}" --name "${names[1]}" --network=none "${cmd[@]}" test
}

case "${1:-}" in
    prepare) prepare ;;
    test) run_tests ;;
    '') host ;;
    *)
        echo "usage: $0" >&2
        exit 2
        ;;
esac
