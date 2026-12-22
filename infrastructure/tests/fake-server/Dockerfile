# AWS 서버 흉내: 부팅(systemd)되는 우분투 24.04 + SSH. infrastructure/tests/server.sh만 쓴다
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus openssh-server sudo curl ca-certificates kmod iptables tzdata \
 && useradd -m -s /bin/bash ubuntu 2>/dev/null; echo 'ubuntu ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ubuntu \
 && systemctl enable ssh && systemctl mask systemd-resolved getty.target
VOLUME /var/lib/rancher
CMD ["/sbin/init"]
