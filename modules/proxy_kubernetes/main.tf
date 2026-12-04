variable "images" {
  default = {
    "head"           = "slmicro62o"
    "head-staging"   = "slmicro62o"
    "5.2-nightly"    = "slmicro62o"
    "5.2-released"   = "slmicro62o"
    "uyuni-master"   = "tumbleweedo"
    "uyuni-released" = "tumbleweedo"
  }
}

locals {
  product_version = var.product_version != null ? var.product_version : var.base_configuration["product_version"]
  kubernetes_storage_class = var.kubernetes_storage_class != null ? var.kubernetes_storage_class : (
    var.kubernetes_storage_backend == "local-path" ? "local-path" : null
  )
}

module "proxy_kubernetes" {
  source = "../host"

  wait_for                      = var.wait_for

  roles                         = ["proxy_kubernetes"]
  connect_to_base_network       = true
  connect_to_additional_network = true
  quantity                      = var.quantity
  base_configuration            = var.base_configuration
  image                         = var.image == "default" ? var.images[local.product_version] : var.image
  name                          = var.name
  use_os_released_updates       = var.use_os_released_updates
  install_salt_bundle           = var.install_salt_bundle
  ssh_key_path                  = var.ssh_key_path
  gpg_keys                      = var.gpg_keys
  ipv6                          = var.ipv6
  additional_repos              = var.additional_repos
  additional_repos_only         = var.additional_repos_only
  additional_packages           = var.additional_packages
  // The runtime is also given here, for the combustion script of the host (see container_runtime of the libvirt backend),
  // with the override of additional_grains, which wins in the grains too
  provider_settings             = merge(var.provider_settings,
    { container_runtime = lookup(var.additional_grains, "container_runtime", var.runtime) })
  additional_disk_size          = var.repository_disk_size
  second_additional_disk_size   = var.database_disk_size
  volume_provider_settings      = var.volume_provider_settings
  provision                     = var.provision
  product_version               = local.product_version

  grains = merge({
    server                          = var.server_configuration["hostname"]
    server_username                 = var.server_configuration["username"]
    server_password                 = var.server_configuration["password"]
    auto_configure                  = var.auto_configure
    container_runtime               = var.runtime
    container_registry              = var.container_registry
    httpd_container_image           = var.httpd_container_image
    salt_broker_container_image     = var.salt_broker_container_image
    squid_container_image           = var.squid_container_image
    ssh_container_image             = var.ssh_container_image
    tftpd_container_image           = var.tftpd_container_image
    container_tag                   = var.container_tag
    helm_chart_url                  = var.helm_chart_url
    helm_chart_name                 = var.helm_chart_name
    proxy_namespace                 = var.proxy_namespace
    proxy_name                      = var.proxy_name
    rke2_version                    = var.rke2_version
    cert_manager_version            = var.cert_manager_version
    cert_manager_namespace          = var.cert_manager_namespace
    kubernetes_storage_class        = local.kubernetes_storage_class
    local_path_provisioner_path     = var.local_path_provisioner_path
    local_path_provisioner_default_class = var.local_path_provisioner_default_class
    local_path_provisioner_reclaim_policy  = var.local_path_provisioner_reclaim_policy
    kubernetes_storage_backend      = var.kubernetes_storage_backend
    mirror                          = var.base_configuration["mirror"]
    use_mirror_images               = var.base_configuration["use_mirror_images"]
    avahi_reflector                 = var.avahi_reflector
    main_disk_size                  = var.main_disk_size
    repository_disk_size            = var.repository_disk_size
    database_disk_size              = var.database_disk_size
    use_devel_oci                   = var.use_devel_oci
  }, var.additional_grains)
}

output "configuration" {
  value = {
    id                   = length(module.proxy_kubernetes.configuration["ids"]) > 0 ? module.proxy_kubernetes.configuration["ids"][0] : null
    hostname             = length(module.proxy_kubernetes.configuration["hostnames"]) > 0 ? module.proxy_kubernetes.configuration["hostnames"][0] : null
    private_mac          = length(module.proxy_kubernetes.configuration["private_macs"]) > 0 ? module.proxy_kubernetes.configuration["private_macs"][0]: null
    private_ip           = 254
    private_name         = "proxy"
    username             = var.server_configuration["username"]
    password             = var.server_configuration["password"]
    runtime              = var.runtime
    container_registry   = var.container_registry
    auto_configure       = var.auto_configure
  }
}

// Same as "configuration", but without waiting for the provisioning of the hosts: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = {
    id                   = length(module.proxy_kubernetes.early_configuration["ids"]) > 0 ? module.proxy_kubernetes.early_configuration["ids"][0] : null
    hostname             = length(module.proxy_kubernetes.early_configuration["hostnames"]) > 0 ? module.proxy_kubernetes.early_configuration["hostnames"][0] : null
    private_mac          = length(module.proxy_kubernetes.early_configuration["private_macs"]) > 0 ? module.proxy_kubernetes.early_configuration["private_macs"][0]: null
    private_ip           = 254
    private_name         = "proxy"
    username             = var.server_configuration["username"]
    password             = var.server_configuration["password"]
    runtime              = var.runtime
    container_registry   = var.container_registry
    auto_configure       = var.auto_configure
  }
}
