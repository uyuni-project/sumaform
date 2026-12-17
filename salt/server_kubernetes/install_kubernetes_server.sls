{% set osfullname = grains['osfullname'] %}
{% set osrelease = grains['osrelease'] %}
{# In external cluster mode this state runs on the controller against /root/.kube/config, so RKE2 host specifics are skipped. #}
{% set is_external_cluster = grains.get('install_kubernetes_server_on_external_cluster') == true %}
{% set is_sles_15_7 = not is_external_cluster and osfullname == 'SLES' and osrelease == '15.7' %}
{% set is_slmicro_6_2 = not is_external_cluster and osfullname == 'SL-Micro' and osrelease == '6.2' %}
{% set is_ubuntu = not is_external_cluster and osfullname == 'Ubuntu' %}
{% set is_tumbleweed = not is_external_cluster and osfullname == 'openSUSE Tumbleweed' %}
{% set helm_chart_directory = "/root/helm-charts" %}
{% set values_yaml_path = helm_chart_directory ~ "/selfsigned/values.yaml" %}
{% set self_signed_path = helm_chart_directory ~ "/selfsigned" %}
{% set kubeconfig = "/root/.kube/config" if is_external_cluster else "/etc/rancher/rke2/rke2.yaml" %}
{% set cert_manager_namespace = grains.get('cert_manager_namespace') %}
{% set server_namespace = grains.get('server_namespace') %}
{# Same mirror selection as server_containerized: mount the CI mirror so the server runs with server.susemanager.fromdir #}
{% set mirror_hostname = (grains.get('server_mounted_mirror') if grains.get('server_mounted_mirror') else grains.get('mirror')) if grains.get('mirror_nfs_server', true) else None %}
{% set mirror_path = "/srv/mirror" if mirror_hostname and not is_external_cluster else "" %}
{% set cc_username = grains.get('cc_username') %}
{% set cc_password = grains.get('cc_password') %}
{% set scc_secret_name = "scc-credentials" if cc_username and cc_password else "" %}
{% set helm_chart_name = grains.get('helm_chart_name') %}
{% set helm_chart_url = grains.get('helm_chart_url') %}
{% set python_helm_chart_path = "/root/helm_chart.py" %}
{% set devel_flag = "--devel" if grains.get('use_devel_oci') else "" %}
{% set server_fqdn = (grains.get('kubernetes_server_fqdn') or grains.get('server')) if is_external_cluster else grains.get('fqdn') %}
{% set var_spacewalk_pv_file = "/root/volume-configuration-var-spacewalk.yml" %}
{% set var_pgsql_pv_file = "/root/volume-configuration-var-pgsql.yml" %}
{# kubernetes_scoped_install: the admin applies the cluster-level objects (server-cluster chart); in-cluster only #}
{% set scoped_install = grains.get('kubernetes_scoped_install') == true and not is_external_cluster %}
{% set cluster_chart_path = helm_chart_directory ~ "/cluster-prerequisites" %}
{% set local_path = true if grains.get('kubernetes_storage_backend') == 'local-path' or grains.get('local_path_provisioner_default_class') == true else false %}
{% if grains.get('kubernetes_create_static_var_spacewalk_pv') == true and local_path == true %}
{% set create_spacewalk_pv = true %}
{% endif %}
{% if grains.get('kubernetes_create_static_var_pgsql_pv') == true and local_path == true %}
{% set create_pgsql_pv = true %}
{% endif %}


variables_server_kubernetes:
  file.managed:
    - name: /etc/profile.d/server_kubernetes_vars.sh
    - contents: |
        export PYTHON_HELM_CHART_PATH={{ python_helm_chart_path }}
        export HELM_CHART_DIRECTORY={{ helm_chart_directory }}
        export SELF_SIGNED_PATH={{ self_signed_path }}
        export VALUES_YAML_PATH={{ values_yaml_path }}
        export HELM_CHART_NAME={{ helm_chart_name }}
        export HELM_CHART_URL={{ helm_chart_url }}
        export DEVEL_FLAG={{ devel_flag }}
        {% if cc_username %}
        export CC_USERNAME={{ cc_username }}
        {% endif %}
        {% if cc_password %}
        export CC_PASSWORD={{ cc_password }}
        {% endif %}
        {% if scc_secret_name %}
        export SCC_SECRET_NAME={{ scc_secret_name }}
        {% endif %}
        {% if create_spacewalk_pv %}
        export SPACEWALK_PV_FILE={{ var_spacewalk_pv_file }}
        {% endif %}
        {% if create_pgsql_pv %}
        export PGSQL_PV_FILE={{ var_pgsql_pv_file }}
        {% endif %}
        {%- if scoped_install %}
        export CLUSTER_PREREQUISITES_PATH={{ cluster_chart_path }}
        {%- endif %}
    - makedirs: True

authorized_keys_buildhost_kube:
  file.append:
    - name: /root/.ssh/authorized_keys
    - source: salt://build_host/keys/id_ed25519.pub
    - makedirs: True

{% if not is_external_cluster %}

ssh_public_key_proxy_kubernetes_server_exchange:
  file.managed:
    - name: /root/.ssh/id_ed25519_proxy.pub
    - source: salt://proxy_kubernetes/proxy_keys/id_ed25519_proxy.pub
    - makedirs: True
    - user: root
    - group: root
    - mode: 700

key_exchange_kubernetes_server:
  file.append:
    - name: /root/.ssh/authorized_keys
    - source: salt://proxy_kubernetes/proxy_keys/id_ed25519_proxy.pub
    - makedirs: True

ssh_private_key_proxy_kubernetes_for_server:
  file.managed:
    - name: /root/.ssh/id_ed25519_server_kubernetes
    - source: salt://server_kubernetes/server_keys/id_ed25519_server_kubernetes
    - makedirs: True
    - user: root
    - group: root
    - mode: 700

ssh_config_server_kubernetes:
  file.managed:
    - name: /root/.ssh/config
    - source: salt://server_kubernetes/config
    - makedirs: True
    - user: root
    - group: root
    - mode: 700

{% if mirror_path %}
# Mount the mirror on the node; the helm chart passes it to the server container
# as /mirror (server.mirror.hostPath), which sets server.susemanager.fromdir
kubernetes_nfs_client:
  pkg.installed:
    - name: nfs-client

kubernetes_non_empty_fstab:
  file.managed:
    - name: /etc/fstab
    - replace: false

kubernetes_mirror_directory:
  mount.mounted:
    - name: {{ mirror_path }}
    - device: {{ mirror_hostname }}:/srv/mirror
    - fstype: nfs
    - mkmnt: True
    - require:
      - file: kubernetes_non_empty_fstab
      - pkg: kubernetes_nfs_client
{% endif %}

{% else %}

external_kubernetes_kubeconfig:
  file.exists:
    - name: {{ kubeconfig }}
    {% if grains.get('kubeconfig_content') %}
    - require:
      # write_kubeconfig is defined in controller/init.sls, which includes this state
      - cmd: write_kubeconfig
    {% endif %}

create_external_kubernetes_uyuni_namespace:
  cmd.run:
    - name: kubectl create namespace {{ server_namespace }}
    - unless: kubectl get namespace {{ server_namespace }}
    - env:
      - KUBECONFIG: {{ kubeconfig }}
    - require:
      # install_kubectl is defined in controller/init.sls, which includes this state
      - pkg: install_kubectl
      - file: external_kubernetes_kubeconfig

{% endif %}

{% if create_spacewalk_pv %}
copy_var_spacewalk_file:
  file.managed:
    - name: {{ var_spacewalk_pv_file }}
    - source: salt://server_kubernetes/volume-configuration-var-spacewalk.yml
    - template: jinja
{% endif %}

{% if create_pgsql_pv %}
copy_var_pgsql_file:
  file.managed:
    - name: {{ var_pgsql_pv_file }}
    - source: salt://server_kubernetes/volume-configuration-var-pgsql.yml
    - template: jinja
{% endif %}

copy_helm_charts_directory:
  file.recurse:
    - name: {{ self_signed_path }}
    - source: salt://server_kubernetes/server-selfsigned
    - user: root
    - group: root

copy_value_yaml_file:
  file.managed:
    - name: {{ self_signed_path }}/values.yaml
    - source: salt://server_kubernetes/values_server.yaml
    - template: jinja
    - context:
        pass_product: admin
        pass_db: admin
        pass_postgres: admin
        pass_reportdb: admin
        fqdn: {{ server_fqdn }}
        cert_manager_namespace: {{ cert_manager_namespace }}
        {% if scoped_install %}
        server_namespace: {{ server_namespace }}
        scoped_install: true
        {% endif %}
        {% if is_external_cluster %}
        container_registry: "{{ grains.get("container_registry") | default('', true) }}"
        {% else %}
        container_registry: {{ grains.get("container_registry")}}
        {% endif %}
        container_tag: "{{ grains.get("container_tag") | default('latest', true) }}"
        deploy_coco_attestation: {{ grains.get("deploy_coco_attestation") }}
        coco_container_image: {{ grains.get("coco_container_image") }}
        coco_container_tag: {{ grains.get("coco_container_tag") }}
        deploy_saline: {{ grains.get("deploy_saline") }}
        saline_container_image: {{ grains.get("saline_container_image") }}
        saline_container_tag: {{ grains.get("saline_container_tag") }}
        deploy_hub_api: {{ grains.get("deploy_hub_api") }}
        hub_api_container_image: {{ grains.get("hub_api_container_image") }}
        hub_api_container_tag: {{ grains.get("hub_api_container_tag") }}
        deploy_tftp: {{ grains.get("deploy_tftp") }}
        tftpd_container_image: {{ grains.get("tftpd_container_image") }}
        tftpd_container_tag: {{ grains.get("tftpd_container_tag") }}
        app_armor_name: {{ 'k8s-systemd-uyuni' if is_sles_15_7 or is_ubuntu else '' }}
        selinuxType: {{ 'uyuni_container_t' if is_tumbleweed or is_slmicro_6_2 else '' }}
        {% if scc_secret_name %}
        scc_secret_name: {{ scc_secret_name }}
        {% endif %}
        mirror_path: "{{ mirror_path }}"

copy_chart_yaml_file:
  file.managed:
    - name: {{ self_signed_path }}/Chart.yaml
    - source: salt://server_kubernetes/Chart_server.yaml
    - template: jinja
    - context:
        oci_name: {{ helm_chart_name }}
        oci_repository: {{ helm_chart_url }}

{% if scoped_install %}
copy_cluster_prerequisites_chart:
  file.recurse:
    - name: {{ cluster_chart_path }}
    - source: salt://server_kubernetes/server-cluster
    - user: root
    - group: root
{% endif %}

{% if not is_external_cluster %}
copy_manifest_uyuni_ingress:
  file.managed:
    - name: /var/lib/rancher/rke2/server/manifests/uyuni-ingress.yaml
    - source: salt://server_kubernetes/uyuni-ingress.yaml
    - template: jinja
    - makedirs: True
    - context:
        java_debugging_on_rke2: {{ grains.get("java_debugging_on_rke2", false) }}
{% endif %}

## Configure apparmor profile for RKE2

{% if is_sles_15_7 or is_ubuntu %}
configure_apparmor_profile_rke2:
  file.managed:
    - name: /etc/apparmor.d/k8s-systemd-uyuni
    - source: salt://server_kubernetes/k8s-systemd-uyuni

apply_apparmor_profile:
  cmd.run:
    - name: apparmor_parser -r /etc/apparmor.d/k8s-systemd-uyuni

{% endif %}

## Configure SELinux for RKE2

{% if is_tumbleweed or is_slmicro_6_2 %}

copy_systemdcontainerpolicy_te:
  file.managed:
    - name: /root/systemdcontainerpolicy.te
    - source: salt://server_kubernetes/systemdcontainerpolicy.te

execute_checkmodule:
  cmd.run:
    - name: checkmodule -M -m -o /root/systemdcontainerpolicy.mod /root/systemdcontainerpolicy.te
    - require:
      - file: copy_systemdcontainerpolicy_te

execute_semodule_package:
  cmd.run:
    - name: semodule_package -o /root/systemdcontainerpolicy.pp -m /root/systemdcontainerpolicy.mod
    - require:
      - cmd: execute_checkmodule

execute_semodule_install:
  cmd.run:
    - name: semodule -i /root/systemdcontainerpolicy.pp
    - require:
      - cmd: execute_semodule_package

{% endif %}

transfer_python_management_file:
  file.managed:
  - name: {{ python_helm_chart_path }}
  - source: salt://kubernetes_common/helm_chart.py
  - makedirs: true
