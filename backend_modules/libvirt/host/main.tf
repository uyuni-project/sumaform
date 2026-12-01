locals {
  overwrite_fqdn = lookup(var.provider_settings, "overwrite_fqdn", "")
  resource_name_prefix = "${var.base_configuration["name_prefix"]}${var.name}"
  manufacturer = lookup(var.provider_settings, "manufacturer", "Intel")
  product      = lookup(var.provider_settings, "product", "Genuine")
  combustion_images  = ["slmicro60o", "slmicro61o", "slmicro62o", "sles160o", "sles161o", "slesforsap160o", "slesforsap161o"]
  // architecture of the hypervisor (x86_64, aarch64, ppc64le...)
  // It sizes resources with "count", so it must be known at plan time: do not read it from a data source
  arch               = lookup(var.provider_settings, "arch", length(regexall("ppc", var.image)) > 0 ? "ppc64le" : length(regexall("arm|raspios", var.image)) > 0 ? "aarch64" : "x86_64")
  gpg_keys = [
    for key in fileset("salt/default/gpg_keys/", "*.key"): {
        path = "/etc/gpg_keys/${key}"
        content = filebase64("salt/default/gpg_keys/${key}")
        encoding = "b64"
        owner = "root:root"
        permissions = "0700"
    }
  ]
  container_runtime = lookup(var.grains, "container_runtime", "")
  product_version = var.product_version != null ? var.product_version : var.base_configuration["product_version"]

  combustion = contains(local.combustion_images, var.image)
  // pseries has no fw_cfg: combustion from a config drive
  // (all ppc64le images are assumed to be like opensuse161ppco: combustion, no cloud-init, 4096-byte sectors)
  combustion_iso = local.arch == "ppc64le"
  provider_settings = merge({
    memory          = 1024
    vcpu            = 1
    running         = true
    mac             = null
    cpu_model       = "custom"
    use_dhcp_ip     = false
    },
    // x86_64 hypervisors: host CPU model, with the x86-64-v2 features required (see cpu_features)
    local.arch == "x86_64" ? { cpu_model = "host-model" } : {},
    // ppc64le hypervisors: pseries machine, 4096-byte disk sectors, combustion CD-ROM on SCSI
    local.arch == "ppc64le" ? { cpu_model = "host-model" } : {},
    // aarch64 hypervisors: virt machine with UEFI firmware, CD-ROMs on SCSI
    local.arch == "aarch64" ? { cpu_model = "host-passthrough" } : {},
    contains(var.roles, "server_containerized") ? { memory = 16384, vcpu = 4 } : {},
    contains(var.roles, "server_kubernetes") ? { memory = 16384, vcpu = 4 } : {},
    contains(var.roles, "server_containerized") && lookup(var.base_configuration, "testsuite", false) ? { memory = 16384, vcpu = 4 } : {},
    contains(var.roles, "server_kubernetes") && lookup(var.base_configuration, "testsuite", false) ? { memory = 16384, vcpu = 4 } : {},
    contains(var.roles, "proxy_containerized") ? { memory = 2048, vcpu = 2 } : {},
    contains(var.roles, "proxy_kubernetes") ? { memory = 2048, vcpu = 2 } : {},
    contains(var.roles, "proxy_containerized") && lookup(var.base_configuration, "testsuite", false) ? { memory = 2048, vcpu = 2 } : {},
    contains(var.roles, "proxy_kubernetes") && lookup(var.base_configuration, "testsuite", false) ? { memory = 2048, vcpu = 2 } : {},
    contains(var.roles, "pxe_boot")? { memory = 2048} : {},
    contains(var.roles, "mirror") ? { memory = 1024 } : {},
    contains(var.roles, "build_host") ? { vcpu = 2 } : {},
    contains(var.roles, "controller") ? { memory = 2048 } : {},
    contains(var.roles, "grafana") ? { memory = 4096 } : {},
    contains(var.roles, "salt_testenv") ? { memory = 4096, vcpu = 2 } : {},
    contains(var.roles, "virthost") ? { memory = 4096, vcpu = 3 } : {},
    contains(var.roles, "jenkins") ? { memory = 16384, vcpu = 4 } : {},
    var.provider_settings,
    contains(var.roles, "virthost") ? { cpu_model = "host-passthrough" } : {})
    cloud_init = length(regexall("o$", var.image)) > 0 && !contains(local.combustion_images, var.image) && local.arch != "ppc64le"
    ignition = length(regexall("-ign$", var.image)) > 0
    add_net = var.base_configuration["additional_network"] != null ? slice(split(".", var.base_configuration["additional_network"]), 0, 3) : []

  domain_names = [for i in range(var.quantity) : "${local.resource_name_prefix}${var.quantity > 1 ? "-${i + 1}" : ""}"]
  pxe_boot     = contains(var.roles, "pxe_boot")
  virthost     = contains(var.roles, "virthost")
  // Raspberry Pi OS needs USB input devices and a virtio GPU, and does not support ACPI
  raspios      = length(regexall("^raspios", var.image)) > 0

  // the libvirt provider does not set any default: mirror what libvirt and the 0.8 provider did
  machine = lookup({ x86_64 = "pc", ppc64le = "pseries", aarch64 = "virt" }, local.arch, null)
  // there is no IDE on pseries nor on virt machines: CD-ROMs go to SCSI there
  cdrom_target = local.arch == "x86_64" ? { dev = "hdd", bus = "ide" } : { dev = "sda", bus = "scsi" }
  // a "custom" CPU without a model means "host-model" with the x86-64-v2 features, required by recent distributions
  cpu_mode     = local.arch == "x86_64" && local.provider_settings["cpu_model"] == "custom" ? "host-model" : local.provider_settings["cpu_model"]
  cpu_features = local.arch == "x86_64" && local.cpu_mode == "host-model" ? ["cx16", "lahf_lm", "pni", "popcnt", "sse4.1", "sse4.2", "ssse3"] : []

  base_image_path = var.base_configuration["use_shared_resources"] ? "${var.base_configuration["pool_path"]}/${var.image}" : var.base_configuration["image_paths"][var.image]

  // base network first, then the additional network (see connect_to_base_network and connect_to_additional_network)
  interfaces = slice(
    [
      {
        index   = 0
        network = var.base_configuration["network_name"]
        bridge  = var.base_configuration["bridge"]
        wait    = true
      },
      {
        index   = 1
        network = var.base_configuration["additional_network_name"]
        bridge  = null
        wait    = false
      },
    ],
    var.connect_to_base_network ? 0 : 1,
    var.base_configuration["additional_network"] != null && var.connect_to_additional_network ? 2 : 1,
  )

  // SMBIOS data: virthosts must not look like QEMU in dmidecode output, PXE-booted machines need a known vendor
  // (DMI types 4 and 17 can not be set with libvirt sysinfo, they keep the QEMU defaults)
  smbios_entry = { name = "manufacturer", value = "SUSE" }
  smbios = local.virthost ? {
    bios       = { entry = [{ name = "vendor", value = "SUSE" }] }
    system     = { entry = [local.smbios_entry] }
    base_board = [{ entry = [local.smbios_entry] }]
    chassis    = { entry = [local.smbios_entry] }
    } : local.pxe_boot ? {
    bios       = null
    system     = { entry = [{ name = "manufacturer", value = local.manufacturer }, { name = "product", value = local.product }] }
    base_board = null
    chassis    = null
  } : null
  // the provider does not report the MAC addresses assigned by libvirt: always set them, stable across runs
  // (one per interface in local.interfaces, by index; the MAC in the provider settings is for the base network)
  macs = [
    for name in local.domain_names : [
      lower(local.provider_settings["mac"] != null ? local.provider_settings["mac"] : join(":", concat(["52", "54", "00"], regexall("..", substr(md5("${name}-0"), 0, 6))))),
      join(":", concat(["52", "54", "00"], regexall("..", substr(md5("${name}-1"), 0, 6)))),
    ]
  ]

  // Firmware Configuration Device key read by combustion or ignition
  fw_cfg_name = local.combustion ? "opt/org.opensuse.combustion/script" : "opt/com.coreos/config"

  user_data = templatefile("${path.module}/user_data.yaml", {
    image               = var.image
    use_mirror_images   = var.base_configuration["use_mirror_images"]
    mirror              = var.base_configuration["mirror"]
    install_salt_bundle = var.install_salt_bundle
    container_server    = contains(var.roles, "server_containerized")
    server_kubernetes    = contains(var.roles, "server_kubernetes")
    container_proxy     = contains(var.roles, "proxy_containerized")
    proxy_kubernetes     = contains(var.roles, "proxy_kubernetes")
    testsuite           = lookup(var.base_configuration, "testsuite", false)
    files               = jsonencode(local.gpg_keys)
    additional_repos    = jsonencode(var.additional_repos)
    product_version     = local.product_version
  })

  network_config = templatefile("${path.module}/network_config.yaml", {
    image            = var.image
    dhcp_dns         = contains(var.roles, "dhcp_dns")
    dhcp_dns_address = join(".", concat(local.add_net, ["53"]))
  })

  combustion_file = templatefile("${path.module}/combustion", {
    gpg_keys = join("\n", [
      for key in local.gpg_keys :
      "mkdir -p `dirname ${key.path}` && echo ${key.content} | base64 -d >${key.path} && rpm --import ${key.path}"
    ])
    use_mirror_images   = var.base_configuration["use_mirror_images"]
    mirror              = var.base_configuration["mirror"]
    install_salt_bundle = var.install_salt_bundle
    container_server    = contains(var.roles, "server_containerized")
    server_kubernetes    = contains(var.roles, "server_kubernetes")
    container_proxy     = contains(var.roles, "proxy_containerized")
    proxy_kubernetes    = contains(var.roles, "proxy_kubernetes")
    container_runtime   = local.container_runtime
    testsuite           = lookup(var.base_configuration, "testsuite", false)
    additional_repos    = join(" ", [
      for key, value in var.additional_repos : "${key}=${value}"
    ])
    image           = var.image
    product_version = local.product_version
  })

  ignition_file = templatefile("${path.module}/config.ign", {
    dhcp_dns         = contains(var.roles, "dhcp_dns")
    dhcp_dns_address = join(".", concat(local.add_net, ["53"]))
  })
}

resource "libvirt_volume" "main_disk" {
  name     = "${local.domain_names[count.index]}-main-disk"
  pool     = var.base_configuration["pool"]
  capacity = var.main_disk_size * 1024 * 1024 * 1024
  count    = var.quantity
  target = {
    format = {
      type = "qcow2"
    }
  }
  backing_store = {
    path = local.base_image_path
    format = {
      type = "qcow2"
    }
  }
}

resource "libvirt_volume" "data_disk" {
  name     = "${local.domain_names[count.index]}-data-disk"
  // needs to be converted to bytes
  capacity = var.additional_disk_size * 1024 * 1024 * 1024
  pool     = lookup(var.volume_provider_settings, "pool", var.base_configuration["pool"])
  count    = var.additional_disk_size > 0 ? var.quantity : 0
  target = {
    format = {
      type = "qcow2"
    }
  }
}

resource "libvirt_volume" "database_disk" {
  name     = "${local.domain_names[count.index]}-database-disk"
  // needs to be converted to bytes
  capacity = var.second_additional_disk_size * 1024 * 1024 * 1024
  pool     = lookup(var.volume_provider_settings, "pool", var.base_configuration["pool"])
  count    = var.second_additional_disk_size > 0 ? var.quantity : 0
  target = {
    format = {
      type = "qcow2"
    }
  }
}

// the cloud-init, combustion and ignition resources only generate local files: upload them to volumes
resource "libvirt_cloudinit_disk" "cloudinit_disk" {
  name           = "${local.domain_names[count.index]}-cloudinit-disk"
  user_data      = local.user_data
  meta_data      = yamlencode({ instance-id = local.domain_names[count.index] })
  network_config = local.network_config
  count          = local.cloud_init ? var.quantity : 0
}

resource "libvirt_volume" "cloudinit_disk" {
  name  = "${local.domain_names[count.index]}-cloudinit-disk"
  pool  = var.base_configuration["pool"]
  count = local.cloud_init ? var.quantity : 0
  target = {
    format = {
      type = "iso"
    }
  }
  create = {
    content = {
      url = libvirt_cloudinit_disk.cloudinit_disk[count.index].path
    }
  }
}

resource "libvirt_combustion" "combustion_disk" {
  name    = "${local.domain_names[count.index]}-combustion-disk"
  content = local.combustion_file
  count   = local.combustion ? var.quantity : 0
}

resource "libvirt_volume" "combustion_disk" {
  name  = "${local.domain_names[count.index]}-combustion-disk"
  pool  = var.base_configuration["pool"]
  count = local.combustion ? var.quantity : 0
  target = {
    format = {
      type = "raw"
    }
  }
  create = {
    content = {
      url = libvirt_combustion.combustion_disk[count.index].path
    }
  }
}

// combustion config drive: an ISO image labelled "combustion" containing combustion/script
resource "terraform_data" "combustion_iso" {
  count            = local.combustion_iso ? var.quantity : 0
  triggers_replace = sha1(local.combustion_file)
  input            = abspath("combustion_isos/${local.domain_names[count.index]}-combustion.iso")

  provisioner "local-exec" {
    environment = {
      SCRIPT = local.combustion_file
      ISO    = self.output
    }
    command = <<-EOT
      set -e
      dir=$(mktemp -d)
      mkdir -p "$dir/combustion" "$(dirname "$ISO")"
      printf '%s' "$SCRIPT" > "$dir/combustion/script"
      mkisofs -quiet -R -J -V combustion -o "$ISO" "$dir"
      rm -rf "$dir"
    EOT
  }

  provisioner "local-exec" {
    when    = destroy
    command = "rm -f ${self.output}"
  }
}

resource "libvirt_volume" "combustion_iso" {
  name  = basename(terraform_data.combustion_iso[count.index].output)
  pool  = var.base_configuration["pool"]
  count = local.combustion_iso ? var.quantity : 0
  target = {
    format = {
      type = "iso"
    }
  }
  create = {
    content = {
      url = terraform_data.combustion_iso[count.index].output
    }
  }
}

resource "libvirt_ignition" "ignition_disk" {
  name    = "${local.domain_names[count.index]}-ignition-disk"
  content = local.ignition_file
  count   = local.ignition ? var.quantity : 0
}

resource "libvirt_volume" "ignition_disk" {
  name  = "${local.domain_names[count.index]}-ignition-disk"
  pool  = var.base_configuration["pool"]
  count = local.ignition ? var.quantity : 0
  target = {
    format = {
      type = "raw"
    }
  }
  create = {
    content = {
      url = libvirt_ignition.ignition_disk[count.index].path
    }
  }
}

resource "libvirt_domain" "domain" {
  name        = local.domain_names[count.index]
  type        = "kvm"
  memory      = local.provider_settings["memory"]
  memory_unit = "MiB"
  vcpu        = local.provider_settings["vcpu"]
  running     = local.provider_settings["running"]
  count       = var.quantity

  os = {
    type         = "hvm"
    type_arch    = local.arch
    type_machine = local.machine
    // aarch64 boots from UEFI flash
    loader          = local.arch == "aarch64" ? "/usr/share/qemu/aavmf-aarch64-code.bin" : null
    loader_type     = local.arch == "aarch64" ? "pflash" : null
    loader_readonly = local.arch == "aarch64" ? "yes" : null
    sm_bios         = local.smbios != null ? { mode = "sysinfo" } : null
    boot_menu       = local.pxe_boot ? { enable = "yes" } : null
  }

  // pseries machines have no ACPI, APIC nor PAE
  features = local.arch == "ppc64le" ? null : {
    acpi = !local.raspios
    apic = local.arch == "x86_64" ? {} : null
    pae  = local.arch == "x86_64"
  }

  // copy host CPU model to guest to get the vmx flag if present
  cpu = {
    mode     = local.cpu_mode
    check    = local.arch == "aarch64" ? "none" : null
    features = [for feature in local.cpu_features : { policy = "require", name = feature }]
  }

  sys_info = concat(
    local.smbios != null ? [{ smbios = local.smbios, fw_cfg = null }] : [],
    // combustion or ignition configuration through the Firmware Configuration Device
    length(libvirt_volume.combustion_disk) == var.quantity || length(libvirt_volume.ignition_disk) == var.quantity ? [{
      smbios = null
      fw_cfg = {
        entry = [{
          name  = local.fw_cfg_name
          // required by the provider, but libvirt considers an empty value as unset
          value = ""
          file  = length(libvirt_volume.combustion_disk) == var.quantity ? libvirt_volume.combustion_disk[count.index].path : libvirt_volume.ignition_disk[count.index].path
        }]
      }
    }] : [],
  )

  devices = {
    // base disk + additional disks if any, then the cloud-init or combustion CD-ROM if any
    disks = concat(
      [
        for index, volume in concat(
          [libvirt_volume.main_disk[count.index]],
          length(libvirt_volume.data_disk) == var.quantity ? [libvirt_volume.data_disk[count.index]] : [],
          length(libvirt_volume.database_disk) == var.quantity ? [libvirt_volume.database_disk[count.index]] : [],
        ) : {
          device = "disk"
          source = { volume = { pool = volume.pool, volume = volume.name } }
          target = { dev = "vd${substr("abcdefghijklmnopqrstuvwxyz", index, 1)}", bus = "virtio" }
          driver = { name = "qemu", type = "qcow2" }
          // the ppc64le images use 4096-byte sectors
          block_io = local.arch == "ppc64le" ? { logical_block_size = 4096, physical_block_size = 4096 } : null
          // PXE-booted machines boot from the network first
          boot = local.pxe_boot && index == 0 ? { order = 2 } : null
        }
      ],
      [
        for volume in concat(
          length(libvirt_volume.cloudinit_disk) == var.quantity ? [libvirt_volume.cloudinit_disk[count.index]] : [],
          length(libvirt_volume.combustion_iso) == var.quantity ? [libvirt_volume.combustion_iso[count.index]] : [],
        ) : {
          device   = "cdrom"
          source   = { volume = { pool = volume.pool, volume = volume.name } }
          target   = local.cdrom_target
          driver   = { name = "qemu", type = "raw" }
          block_io = null
          boot     = null
        }
      ],
    )

    interfaces = [
      for interface in local.interfaces : {
        source = interface.bridge != null ? { bridge = { bridge = interface.bridge }, network = null } : { bridge = null, network = { network = interface.network } }
        model  = { type = "virtio" }
        mac    = { address = local.macs[count.index][interface.index] }
        // only consider IPv4 addresses (IPv6 link-local addresses are always present)
        wait_for_ip = interface.wait ? { source = "any", network = "0.0.0.0/0", timeout = 300 } : null
        boot        = local.pxe_boot && interface.bridge == null && interface.index == local.interfaces[0].index ? { order = 1 } : null
      }
    ]

    // virtio-scsi controller for the CD-ROMs, as there is no IDE on these machines
    controllers = concat(
      local.arch != "x86_64" ? [{ type = "scsi", index = 0, model = "virtio-scsi" }] : [],
      local.raspios ? [{ type = "usb", index = 0, model = "qemu-xhci" }] : [],
    )

    inputs = local.raspios ? [{ type = "keyboard", bus = "usb" }, { type = "mouse", bus = "usb" }] : null

    videos = local.raspios ? [{ model = { type = "virtio", vram = 65536, heads = 1, primary = "yes" } }] : null

    channels = [{
      source = { unix = {} }
      target = { virt_io = { name = "org.qemu.guest_agent.0" } }
    }]

    rngs = local.arch == "aarch64" ? null : [{
      model   = "virtio"
      backend = { random = "/dev/urandom" }
    }]

    // without source, libvirt defaults to pty consoles
    consoles = [
      { target = { type = "serial", port = 0 } },
      { target = { type = "virtio", port = 1 } },
    ]

    graphics = [{
      vnc = {
        auto_port = true
        listeners = [{ address = { address = "0.0.0.0" } }]
      }
    }]
  }
}

data "libvirt_domain_interface_addresses" "domain" {
  count  = var.quantity
  domain = libvirt_domain.domain[count.index].uuid
  source = "any"
}

locals {
  // addresses of the first interface of each domain, and only the IPv4 ones
  ipaddrs = [
    for index, addresses in data.libvirt_domain_interface_addresses.domain : flatten([
      for interface in addresses.interfaces : [
        for address in interface.addrs : address.addr
      ] if length(local.interfaces) > 0 && lower(coalesce(interface.hwaddr, "-")) == local.macs[index][local.interfaces[0].index]
    ])
  ]
  ipv4addrs = [for addresses in local.ipaddrs : [for address in addresses : address if !can(regex(":", address))]]
}

resource "terraform_data" "provisioning" {
  depends_on = [libvirt_domain.domain]

  triggers_replace = {
    main_volume_id = length(libvirt_volume.main_disk) == var.quantity ? libvirt_volume.main_disk[count.index].id : null
    // the domain id is the runtime id, that changes at every start: use the UUID
    domain_id      = length(libvirt_domain.domain) == var.quantity ? libvirt_domain.domain[count.index].uuid : null
    grains_subset = yamlencode(
      {
        domain                    = var.base_configuration["domain"]
        use_avahi                 = var.base_configuration["use_avahi"]
        timezone                  = var.base_configuration["timezone"]
        use_ntp                   = var.base_configuration["use_ntp"]
        testsuite                 = var.base_configuration["testsuite"]
        roles                     = var.roles
        use_os_released_updates   = var.use_os_released_updates
        install_salt_bundle       = var.install_salt_bundle
        additional_repos          = var.additional_repos
        additional_repos_only     = var.additional_repos_only
        additional_certs          = var.additional_certs
        additional_packages       = var.additional_packages
        swap_file_size            = var.swap_file_size
        authorized_keys           = var.ssh_key_path
        gpg_keys                  = var.gpg_keys
        ipv6                      = var.ipv6
    })
  }

  provisioner "local-exec" {
    environment = {
      HOST          = local.overwrite_fqdn != "" ? local.overwrite_fqdn : "${libvirt_domain.domain[count.index].name}.${var.base_configuration["domain"]}"
      IP_FROM_LEASE = local.overwrite_fqdn == "" ? join(" ", local.ipv4addrs[count.index]) : ""
      USE_DHCP_IP   = local.provider_settings["use_dhcp_ip"] ? "true" : "false"
    }
    command = <<-EOF
      IP=""

      # Extract IPv4 from libvirt DHCP lease if available
      if [ -n "$IP_FROM_LEASE" ]; then
        for addr in $IP_FROM_LEASE; do
          if echo "$addr" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
            IP="$addr"
            break
          fi
        done
      fi

      if [ "$USE_DHCP_IP" = "true" ]; then
        # DHCP IP mode: use lease IP directly, no DNS resolution
        if [ -z "$IP" ]; then
          echo "ERROR: no IPv4 address in DHCP lease for $HOST" >&2
          exit 1
        fi
      else
        # DNS mode: fall back through resolution methods if lease IP unavailable
        if [ -z "$IP" ]; then
          IP=$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{print $1; exit}')
        fi
        if [ -z "$IP" ] && command -v avahi-resolve >/dev/null 2>&1; then
          IP=$(avahi-resolve --name "$HOST" 2>/dev/null | awk '{print $2}' | head -1)
        fi
        if [ -z "$IP" ]; then
          IP=$(host -t A "$HOST" 2>/dev/null | awk '/has address/{print $4}' | head -1)
        fi
        if [ -z "$IP" ]; then
          echo "WARN: could not pre-resolve $HOST to an IPv4 address, trying by name" >&2
          IP="$HOST"
        fi
      fi

      for i in $(seq 1 24); do
        nc -4 -z -w5 "$IP" 22 2>/dev/null && exit 0
        sleep 5
      done
      echo "ERROR: timed out waiting for SSH on $HOST ($IP)" >&2
      exit 1
    EOF
  }

  count = var.provision ? var.quantity : 0

  connection {
    host     = local.overwrite_fqdn != "" ? local.overwrite_fqdn : (
      local.provider_settings["use_dhcp_ip"]
      ? local.ipv4addrs[count.index][0]
      : "${libvirt_domain.domain[count.index].name}.${var.base_configuration["domain"]}"
    )
    user     = "root"
    password = var.vm_password
    // ssh connection through a bastion host
    bastion_host        = lookup(var.provider_settings, "bastion_host", var.base_configuration["bastion_host"])
    bastion_host_key    = lookup(var.provider_settings, "bastion_host_key", var.base_configuration["bastion_host_key"])
    bastion_port        = lookup(var.provider_settings, "bastion_port", var.base_configuration["bastion_port"])
    bastion_user        = lookup(var.provider_settings, "bastion_user", var.base_configuration["bastion_user"])
    bastion_password    = lookup(var.provider_settings, "bastion_password", var.base_configuration["bastion_password"])
    bastion_private_key = lookup(var.provider_settings, "bastion_private_key", var.base_configuration["bastion_private_key"])
    bastion_certificate = lookup(var.provider_settings, "bastion_certificate", var.base_configuration["bastion_certificate"])
  }

  provisioner "file" {
    source      = "salt"
    destination = "/root"
  }

  provisioner "file" {
    content = yamlencode(merge(
      {
        hostname                  = local.overwrite_fqdn != "" ? split(".", local.overwrite_fqdn)[0] : "${local.resource_name_prefix}${var.quantity > 1 ? "-${count.index + 1}" : ""}"
        domain                    = var.base_configuration["domain"]
        use_avahi                 = var.base_configuration["use_avahi"]
        additional_network        = var.base_configuration["additional_network"]
        timezone                  = var.base_configuration["timezone"]
        use_ntp                   = var.base_configuration["use_ntp"]
        testsuite                 = var.base_configuration["testsuite"]
        roles                     = var.roles
        use_os_released_updates   = var.use_os_released_updates
        install_salt_bundle       = var.install_salt_bundle
        additional_repos          = var.additional_repos
        additional_repos_only     = var.additional_repos_only
        additional_certs          = var.additional_certs
        additional_packages       = var.additional_packages
        swap_file_size            = var.swap_file_size
        product_version           = local.product_version
        authorized_keys = concat(
          var.base_configuration["ssh_key_path"] != null ? [trimspace(file(var.base_configuration["ssh_key_path"]))] : [],
          var.ssh_key_path != null ? [trimspace(file(var.ssh_key_path))] : [],
        )
        gpg_keys                      = var.gpg_keys
        connect_to_base_network       = var.connect_to_base_network
        connect_to_additional_network = var.connect_to_additional_network
        reset_ids                     = true
        ipv6                          = var.ipv6
        data_disk_device              = contains(var.roles, "server_containerized") || contains(var.roles, "server_kubernetes") || contains(var.roles, "mirror") || contains(var.roles, "jenkins") ? "vdb" : null
        second_data_disk_device       = contains(var.roles, "server_containerized") || contains(var.roles, "server_kubernetes") || contains(var.roles, "mirror") || contains(var.roles, "jenkins") ? "vdc" : null
        provider                      = "libvirt"
      },
      var.grains))
    destination = "/tmp/grains"
  }

  provisioner "remote-exec" {
    inline = [
      "bash /root/salt/wait_for_salt.sh",
    ]
  }

  provisioner "remote-exec" {
    inline = [
      "bash /root/salt/first_deployment_highstate.sh",
    ]
  }

  provisioner "remote-exec" {
    inline = [
      "bash /root/salt/post_provisioning_cleanup.sh",
    ]
  }
}

output "configuration" {
  depends_on = [libvirt_domain.domain, terraform_data.provisioning]
  value = {
    ids       = libvirt_domain.domain[*].uuid
    hostnames = [for value_used in libvirt_domain.domain : local.overwrite_fqdn != "" ? local.overwrite_fqdn : "${value_used.name}.${var.base_configuration["domain"]}"]
    // MAC addresses of the first and of the second interface, whatever networks they are connected to
    macaddrs     = [for index in range(length(libvirt_domain.domain)) : local.macs[index][local.interfaces[0].index] if length(local.interfaces) > 0]
    private_macs = [for index in range(length(libvirt_domain.domain)) : local.macs[index][local.interfaces[1].index] if length(local.interfaces) > 1]
    ipaddrs      = [for index in range(length(libvirt_domain.domain)) : local.ipaddrs[index] if length(local.interfaces) > 0]
  }
}
