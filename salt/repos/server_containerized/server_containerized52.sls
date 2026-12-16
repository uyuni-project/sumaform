{% if 'server_containerized' in grains.get('roles')  %}

{% if grains.get("os") == 'SUSE' %}
{% if grains['osfullname'] == 'SL-Micro' %}

{% if '5.2-released' in grains['product_version'] %}
# Commented out because we already add this repo in cloud-init:
# container_utils_pool_repo:
#   pkgrepo.managed:
#     - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/Multi-Linux-Manager-Server/5.2/{{ grains.get("cpuarch") }}/product
#     - refresh: True
#     - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/Multi-Linux-Manager-Server/5.2/{{ grains.get("cpuarch") }}/product/repodata/repomd.xml.key
# container_utils_updates_repo:
#   pkgrepo.managed:
#     - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/Multi-Linux-Manager-Server/5.2/{{ grains.get("cpuarch") }}/update
#     - refresh: True
#     - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/Multi-Linux-Manager-Server/5.2/{{ grains.get("cpuarch") }}/update/repodata/repomd.xml.key
{% endif %}

{% if '5.2-nightly' in grains['product_version'] %}
# Commented out because we already add this repo in cloud-init:
# manager52_repo:
#   pkgrepo.managed:
#     - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/Devel:/Galaxy:/Manager:/5.2:/MLM-Products/images/repo/Multi-Linux-Manager-Server-5.2-{{ grains.get("cpuarch") }}
#     - refresh: True
#     - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/Devel:/Galaxy:/Manager:/5.2:/MLM-Products/images/repo/Multi-Linux-Manager-Server-5.2-{{ grains.get("cpuarch") }}/repodata/repomd.xml.key
{% endif %}

{% elif grains['osfullname'] == 'SLES' %}
ca_suse_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("download.opensuse.org", true) }}/repositories/SUSE:/CA/SLE_15_SP7
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("download.opensuse.org", true) }}/repositories/SUSE:/CA/SLE_15_SP7/repodata/repomd.xml.key

containers_pool_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/SLE-Module-Containers/15-SP7/{{ grains.get("cpuarch") }}/product
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/SLE-Module-Containers/15-SP7/{{ grains.get("cpuarch") }}/product/repodata/repomd.xml.key

containers_updates_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/SLE-Module-Containers/15-SP7/{{ grains.get("cpuarch") }}/update
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/SLE-Module-Containers/15-SP7/{{ grains.get("cpuarch") }}/update/repodata/repomd.xml.key

# venv-salt-minion: client tools are skipped on server roles and the server repos do not ship it
server_tools_update_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/MultiLinuxManagerTools/SLE-15/{{ grains.get("cpuarch") }}/update/
    - refresh: True

{% if '5.2-released' in grains['product_version'] %}
container_utils_pool_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/Multi-Linux-Manager-Server-SLE/5.2/{{ grains.get("cpuarch") }}/product
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Products/Multi-Linux-Manager-Server-SLE/5.2/{{ grains.get("cpuarch") }}/product/repodata/repomd.xml.key
container_utils_updates_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/Multi-Linux-Manager-Server-SLE/5.2/{{ grains.get("cpuarch") }}/update
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/SUSE/Updates/Multi-Linux-Manager-Server-SLE/5.2/{{ grains.get("cpuarch") }}/update/repodata/repomd.xml.key
{% endif %}

{% if '5.2-nightly' in grains['product_version'] %}
manager52_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/Devel:/Galaxy:/Manager:/5.2:/MLM-Products-SLE15/images/repo/SUSE-Multi-Linux-Manager-Server-SLE-5.2-POOL-{{ grains.get("cpuarch") }}-Media1
    - refresh: True
    - gpgkey: http://{{ grains.get("mirror") | default("dist.suse.de/ibs", true) }}/Devel:/Galaxy:/Manager:/5.2:/MLM-Products-SLE15/images/repo/SUSE-Multi-Linux-Manager-Server-SLE-5.2-POOL-{{ grains.get("cpuarch") }}-Media1/repodata/repomd.xml.key
{% endif %}

{% endif %}
{% endif %}
{% endif %}


# WORKAROUND: see github:saltstack/salt#10852
{{ sls }}_nop:
  test.nop: []
