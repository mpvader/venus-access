#!/bin/sh
# Builds venus-access and runs its tests against the real localsettings, in
# a throwaway Ubuntu container as root, since venus-access uses fixed paths
# such as /service and /run. Needs podman or docker.
#
# LOCALSETTINGS=<dir> tests against that localsettings checkout instead of
# a fresh clone of its master.

set -e

if [ "$1" != --inside ]; then
	src=$(cd "$(dirname "$0")/.." && pwd)
	engine=$(command -v podman || command -v docker)
	set -- -v "$src:/src:ro,Z"
	if [ -n "$LOCALSETTINGS" ]; then
		set -- "$@" -v "$(cd "$LOCALSETTINGS" && pwd):/localsettings:ro,Z"
	fi
	exec "$engine" run --rm "$@" \
		docker.io/library/ubuntu:24.04 /src/test/run-in-container.sh --inside
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -qq --no-install-recommends >/dev/null \
	ca-certificates dbus-daemon faketime g++ git make qt6-base-dev \
	python3 python3-dbus python3-gi python3-lxml python3-psutil

if [ ! -d /localsettings ]; then
	git clone -q --depth 1 https://github.com/victronenergy/localsettings /localsettings
fi

mkdir /build
cd /build
qmake6 /src >/dev/null
make -s -j"$(nproc)" >/dev/null

# Stand-ins for what venus-access expects on a GX.
mkdir -p /service /usr/share/support-keys /opt/victronenergy/venus-platform
touch /usr/share/support-keys/authorized_keys
cat >/opt/victronenergy/venus-platform/svectl <<'EOF'
#!/bin/sh
# svectl -s <service> [-r]: install or remove /service/<service>
if [ "$3" = -r ]; then rm -rf "/service/$2"; else mkdir -p "/service/$2"; fi
EOF
chmod +x /opt/victronenergy/venus-platform/svectl

VENUS_ACCESS=/build/venus-access LOCALSETTINGS=/localsettings \
	dbus-run-session -- python3 /src/test/test_remote_support.py
