{# The sumaform tools repository provides apt-mirror (mirror) and evil-minions #}
{% if grains['os'] == 'SUSE' and (
      'mirror' in grains.get('roles') or
      grains.get('evil_minion_count')
) %}

{# Repository names in systemsmanagement:sumaform:tools #}
{% set path = none %}
{% if grains['osfullname'] == 'Leap' %}
{# sumaform:tools has no openSUSE_Leap_16.1 build: every Leap 16 minor uses the 16.0 one #}
{% set path = 'openSUSE_Leap_16.0' if grains['osrelease_info'][0] == 16 else 'openSUSE_Leap_' + grains['osrelease'] %}
{% elif grains['osfullname'] == 'openSUSE Tumbleweed' %}
{% set path = 'openSUSE_Tumbleweed' %}
{% elif grains['osfullname'] == 'SL-Micro' and grains['osrelease'].startswith('6.') %}
{% set path = 'SL_Micro6' %}
{% elif grains['osfullname'] == 'SLES' %}
{% set path = {
     '12.5': 'SLE_12_SP5',
     '15.4': 'SLE_15_SP4',
     '15.5': 'SLE_15_SP5',
     '15.6': 'SLE_15_SP6',
     '15.7': '15.7',
   }.get(grains['osrelease']) %}
{% endif %}

{% if path %}
tools_repo:
  pkgrepo.managed:
    - baseurl: http://{{ grains.get("mirror") | default("downloadcontent.opensuse.org", true) }}/repositories/systemsmanagement:/sumaform:/tools/{{path}}/
    - refresh: True
    - gpgcheck: 1
    - gpgkey: http://{{ grains.get("mirror") | default("downloadcontent.opensuse.org", true) }}/repositories/systemsmanagement:/sumaform:/tools/{{path}}/repodata/repomd.xml.key
{% else %}
tools_repo:
  test.fail_without_changes:
    - name: The sumaform tools repository (apt-mirror, evil-minions) is not available for {{ grains['osfullname'] }} {{ grains['osrelease'] }}
{% endif %}

{% endif %}

# WORKAROUND: see github:saltstack/salt#10852
{{ sls }}_nop:
  test.nop: []
