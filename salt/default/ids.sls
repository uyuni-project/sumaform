{% set needs_dbus_tools = grains['os_family'] == 'RedHat' and grains['osfinger'] in ['Red Hat Enterprise Linux-9', 'Amazon Linux-2023'] %}

{% if needs_dbus_tools %}
install_dbus_uuidgen:
  pkg.installed:
    - pkgs:
      - dbus-tools
{% endif %}

systemd_machine_id:
  cmd.run:
    - name: |
        bash -c '
        rm -f /etc/machine-id
        rm -f /var/lib/dbus/machine-id
        mkdir -p /var/lib/dbus
        dbus-uuidgen --ensure
        systemd-machine-id-setup
        new_id="$(cat /etc/machine-id)"
        mkdir -p "/var/log/journal/$new_id"
        for d in /var/log/journal/*; do
          [ "$(basename "$d")" != "$new_id" ] || continue
          [ -d "$d" ] || continue
          find "$d" -mindepth 1 -maxdepth 1 -exec mv -n -t "/var/log/journal/$new_id/" {} + || true
        done
        # journald keeps writing under the machine-id it started with: restart it to use the new one
        systemctl restart systemd-journald || true
        touch /etc/machine-id-already-setup
        '
    - creates: /etc/machine-id-already-setup
    - onlyif: test -f /usr/bin/systemd-machine-id-setup -o -f /bin/systemd-machine-id-setup
{% if needs_dbus_tools %}
    - require:
      - pkg: install_dbus_uuidgen
{% endif %}

dbus_machine_id:
  cmd.run:
    - name: rm -f /var/lib/dbus/machine-id && dbus-uuidgen --ensure
    - creates: /var/lib/dbus/machine-id
    - unless: test -f /usr/bin/systemd-machine-id-setup -o -f /bin/systemd-machine-id-setup
{% if needs_dbus_tools %}
    - require:
      - pkg: install_dbus_uuidgen
{% endif %}

minion_id_cleared:
  file.absent:
{% if grains['install_salt_bundle'] %}
    - name: /etc/venv-salt-minion/minion_id
{% else %}
    - name: /etc/salt/minion_id
{% endif %}
