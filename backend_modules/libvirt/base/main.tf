
locals {
  images_used = var.use_shared_resources ? [] : var.images
  image_urls = {
    almalinux8o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://repo.almalinux.org"}/almalinux/8/cloud/x86_64/images/AlmaLinux-8-GenericCloud-latest.x86_64.qcow2"
    almalinux9o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://repo.almalinux.org"}/almalinux/9/cloud/x86_64/images/AlmaLinux-9-GenericCloud-latest.x86_64.qcow2"
    almalinux10o             = "${var.use_mirror_images ? "http://${var.mirror}" : "http://repo.almalinux.org"}/almalinux/10/cloud/x86_64/images/AlmaLinux-10-GenericCloud-latest.x86_64.qcow2"
    amazonlinux2023o         = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cdn.amazonlinux.com"}/al2023/os-images/2023.11.20260413.0/kvm/al2023-kvm-2023.11.20260413.0-kernel-6.1-x86_64.xfs.gpt.qcow2"
    centos7o                 = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cloud.centos.org"}/centos/7/images/CentOS-7-x86_64-GenericCloud.qcow2"
    libertylinux9o           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://zenon.suse.de"}/download/suma/sll9.7-cloud.qcow2"
    libertylinux10o          = "${var.use_mirror_images ? "http://${var.mirror}" : "http://zenon.suse.de"}/download/suma/sll10.1-cloud.qcow2"
    openeuler2403o           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://repo.openeuler.org"}/openEuler-24.03-LTS-SP1/virtual_machine_img/x86_64/openEuler-24.03-LTS-SP1-x86_64.qcow2.xz"
    oraclelinux8o            = "${var.use_mirror_images ? "http://${var.mirror}" : "http://yum.oracle.com"}/templates/OracleLinux/OL8/u10/x86_64/OL8U10_x86_64-kvm-b271.qcow2"
    oraclelinux9o            = "${var.use_mirror_images ? "http://${var.mirror}" : "http://yum.oracle.com"}/templates/OracleLinux/OL9/u7/x86_64/OL9U7_x86_64-kvm-b269.qcow2"
    oraclelinux10o           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://yum.oracle.com"}/templates/OracleLinux/OL10/u1/x86_64/OL10U1_x86_64-kvm-b270.qcow2"
    rocky8o                  = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.rockylinux.org"}/pub/rocky/8/images/x86_64/Rocky-8-GenericCloud.latest.x86_64.qcow2"
    rocky9o                  = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.rockylinux.org"}/pub/rocky/9/images/x86_64/Rocky-9-GenericCloud.latest.x86_64.qcow2"
    rocky10o                 = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.rockylinux.org"}/pub/rocky/10/images/x86_64/Rocky-10-GenericCloud-Base.latest.x86_64.qcow2"
    opensuse160o             = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/distribution/leap/16.0/appliances/Leap-16.0-Minimal-VM.x86_64-Cloud.qcow2"
    opensuse161armo          = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/distribution/leap/16.1/appliances/Leap-16.1-Minimal-VM.aarch64-Cloud.qcow2"
    opensuse161ppco          = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/distribution/leap/16.1/appliances/Leap-16.1-Minimal-VM.ppc64le-ppc64le-4096-qcow2.qcow2"
    sles15sp4o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLE-15-SP4-Minimal-GM/SLES15-SP4-Minimal-VM.x86_64-OpenStack-Cloud-GM.qcow2"
    sles15sp5o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLE-15-SP5-Minimal-GM/SLES15-SP5-Minimal-VM.x86_64-Cloud-GM.qcow2"
    sles15sp6o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLE-15-SP6-Minimal-GM/SLES15-SP6-Minimal-VM.x86_64-Cloud-GM.qcow2"
    sles15sp7o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLE-15-SP7-Minimal-GM/SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2"
    sles160o                 = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLES-16-GM/SLES-16.0-Minimal-VM.x86_64-Cloud-GM.qcow2"
    sles161o                 = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLES-16.1-GM/SLES-16.1-Minimal-VM.x86_64-Cloud-GM.qcow2"
    slesforsap160o           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLES-16-GM/SLES-SAP-16.0-Minimal-VM-x86_64-Cloud-GM.qcow2"
    slesforsap161o           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLES-16.1-GM/SLES-SAP-16.1-Minimal-VM-x86_64-Cloud-GM.qcow2"
    sles12sp5o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://dist.suse.de"}/install/SLE-12-SP5-JeOS-GM/SLES12-SP5-JeOS.x86_64-12.5-OpenStack-Cloud-GM.qcow2"
    ubuntu2204o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cloud-images.ubuntu.com"}/jammy/current/jammy-server-cloudimg-amd64.img"
    ubuntu2404o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cloud-images.ubuntu.com"}/noble/current/noble-server-cloudimg-amd64.img"
    ubuntu2604o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cloud-images.ubuntu.com"}/resolute/current/resolute-server-cloudimg-amd64.img"
    debian13o                = "${var.use_mirror_images ? "http://${var.mirror}" : "http://cloud.debian.org"}/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2"
    raspios13o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://minima-mirror-ci-bv.mgr.suse.de"}/images/raspberrypi-testing.qcow2"
    slemicro53-ign           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_53/SLE-Micro.x86_64-sumaform.qcow2"
    slemicro54-ign           = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_54/SLE-Micro.x86_64-sumaform.qcow2"
    slemicro55o              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_55/SLE-Micro.x86_64-sumaform.qcow2"
    slmicro60o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_60/SL-Micro.x86_64-sumaform.qcow2"
    slmicro61o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_61/SL-Micro.x86_64-sumaform.qcow2"
    slmicro62o               = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/repositories/systemsmanagement:/sumaform:/images:/microos/images_62/SL-Micro.x86_64-sumaform.qcow2"
    tumbleweedo              = "${var.use_mirror_images ? "http://${var.mirror}" : "http://download.opensuse.org"}/tumbleweed/appliances/openSUSE-Tumbleweed-Minimal-VM.x86_64-Cloud.qcow2"
  }
  compressed_images = toset(["openeuler2403o"])
  pool               = lookup(var.provider_settings, "pool", "default")
  network_name       = lookup(var.provider_settings, "network_name", "default")
  bridge             = lookup(var.provider_settings, "bridge", null)
  additional_network = lookup(var.provider_settings, "additional_network", null)
  // only used with shared resources, to find the base images that are not managed here
  pool_path          = lookup(var.provider_settings, "pool_path", "/var/lib/libvirt/images")
}

resource "terraform_data" "decompressed_images" {
  for_each = setintersection(local.compressed_images, local.images_used)

  provisioner "local-exec" {
    command = <<EOT
      if [ ! -f "decompressed_images/${each.value}.qcow2" ]; then
        mkdir -p decompressed_images
        echo "Downloading and decompressing ${each.value}..."
        curl -sS -L -o "decompressed_images/${each.value}.qcow2.xz" "${local.image_urls[each.value]}"
        xz -d "decompressed_images/${each.value}.qcow2.xz"
      else
        echo "${each.value}.qcow2 is already present in decompressed_images/ directory"
      fi
    EOT
  }
}

resource "libvirt_volume" "volumes" {
  for_each = local.images_used

  name = "${var.name_prefix}${each.value}"
  pool = local.pool
  target = {
    format = {
      type = "qcow2"
    }
  }
  create = {
    content = {
      // local files need an absolute path
      url = contains(local.compressed_images, each.value) ? abspath("decompressed_images/${each.value}.qcow2") : local.image_urls[each.value]
    }
  }

  depends_on = [
    terraform_data.decompressed_images
  ]
}

resource "terraform_data" "cleanup_decompressed_images" {
  provisioner "local-exec" {
    when = destroy
    command = "[ -d decompressed_images ] && rm -r decompressed_images/ || true"
  }
}

// isolated network (no forward element), without DHCP nor DNS
resource "libvirt_network" "additional_network" {
  count     = local.additional_network == null ? 0 : 1
  name      = "${var.name_prefix}private"
  autostart = true
  ips = [
    {
      address = cidrhost(local.additional_network, 1)
      prefix  = tonumber(split("/", local.additional_network)[1])
    }
  ]
  dns = {
    enable = "no"
  }
}

output "configuration" {
  depends_on = [
    libvirt_volume.volumes,
    libvirt_network.additional_network,
  ]
  value = {
    additional_network      = local.additional_network
    additional_network_id   = join(",", libvirt_network.additional_network.*.id)
    additional_network_name = join(",", libvirt_network.additional_network.*.name)

    // base images: the libvirt provider needs their path to use them as backing stores
    image_paths = { for image, volume in libvirt_volume.volumes : image => volume.path }
    pool_path   = local.pool_path

    pool                = local.pool
    network_name        = local.bridge == null ? local.network_name : null
    bridge              = local.bridge
    bastion_host        = lookup(var.provider_settings, "bastion_host", null)
    bastion_host_key    = lookup(var.provider_settings, "bastion_host_key", null)
    bastion_port        = lookup(var.provider_settings, "bastion_port", null)
    bastion_user        = lookup(var.provider_settings, "bastion_user", null)
    bastion_password    = lookup(var.provider_settings, "bastion_password", null)
    bastion_private_key = lookup(var.provider_settings, "bastion_private_key", null)
    bastion_certificate = lookup(var.provider_settings, "bastion_certificate", null)
  }
}
