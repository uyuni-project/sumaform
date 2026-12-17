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

module "server_kubernetes" {
  source = "../host"

  base_configuration            = var.base_configuration
  name                          = var.name
  roles                         = ["server_kubernetes"]
  use_os_released_updates       = var.use_os_released_updates
  install_salt_bundle           = var.install_salt_bundle
  additional_repos              = var.additional_repos
  additional_repos_only         = var.additional_repos_only
  additional_certs              = var.additional_certs
  additional_packages           = var.additional_packages
  quantity                      = var.quantity
  swap_file_size                = var.swap_file_size
  ssh_key_path                  = var.ssh_key_path
  gpg_keys                      = var.gpg_keys
  ipv6                          = var.ipv6
  connect_to_base_network       = true
  connect_to_additional_network = false
  image                         = var.image == "default" ? var.images[local.product_version] : var.image
  provision                     = var.provision
  // The runtime is also given here, for the combustion script of the host (see container_runtime of the libvirt backend),
  // with the override of additional_grains, which wins in the grains too
  provider_settings             = merge(var.provider_settings,
    { container_runtime = lookup(var.additional_grains, "container_runtime", var.runtime) })
  main_disk_size                = var.main_disk_size
  additional_disk_size          = var.repository_disk_size
  second_additional_disk_size   = var.database_disk_size
  volume_provider_settings      = var.volume_provider_settings
  product_version               = local.product_version
  disable_firewall              = var.disable_firewall

  grains = merge({
    container_runtime              = var.runtime
    container_registry             = var.container_registry
    container_image                = var.container_image
    container_tag                  = var.container_tag
    db_container_registry          = var.db_container_registry
    db_container_image             = var.db_container_image
    db_container_tag               = var.db_container_tag
    helm_chart_url                 = var.helm_chart_url
    helm_chart_name                = var.helm_chart_name
    server_namespace               = var.server_namespace
    server_name                    = var.server_name
    rke2_version                   = var.rke2_version
    cert_manager_version           = var.cert_manager_version
    cert_manager_namespace         = var.cert_manager_namespace
    cc_username                    = var.base_configuration["cc_username"]
    cc_password                    = var.base_configuration["cc_password"]
    scc_slmicro_pass               = var.scc_slmicro_pass
    channels                       = var.channels
    mirror                         = var.base_configuration["mirror"]
    use_mirror_images              = var.base_configuration["use_mirror_images"]
    server_mounted_mirror          = var.server_mounted_mirror
    server_username                = var.server_username
    server_password                = var.server_password
    java_debugging                 = var.java_debugging
    java_hibernate_debugging       = var.java_hibernate_debugging
    java_salt_debugging            = var.java_salt_debugging
    from_email                     = var.from_email
    traceback_email                = var.traceback_email
    main_disk_size                 = var.main_disk_size
    repository_disk_size           = var.repository_disk_size
    database_disk_size             = var.database_disk_size
    skip_changelog_import          = var.skip_changelog_import
    create_first_user              = true
    mgr_sync_autologin             = var.mgr_sync_autologin
    create_sample_channel          = var.create_sample_channel
    create_sample_activation_key   = var.create_sample_activation_key
    create_sample_bootstrap_script = var.create_sample_bootstrap_script
    publish_private_ssl_key        = var.publish_private_ssl_key
    auto_accept                    = var.auto_accept
    disable_auto_bootstrap         = var.disable_auto_bootstrap
    disable_auto_channel_sync      = var.disable_auto_channel_sync
    large_deployment               = var.large_deployment
    beta_enabled                   = var.beta_enabled
    additional_repos               = var.additional_repos
    enable_oval_metadata           = var.enable_oval_metadata
    use_devel_oci                  = var.use_devel_oci
    scc_slmicro_pass               = var.scc_slmicro_pass
    deploy_coco_attestation        = var.deploy_coco_attestation
    coco_container_image           = var.coco_container_image
    coco_container_tag             = var.coco_container_tag
    deploy_saline                  = var.deploy_saline
    saline_container_image         = var.saline_container_image
    saline_container_tag           = var.saline_container_tag
    deploy_hub_api                 = var.deploy_hub_api
    hub_api_container_image        = var.hub_api_container_image
    hub_api_container_tag          = var.hub_api_container_tag
    deploy_tftp                    = var.deploy_tftp
    tftpd_container_image          = var.tftpd_container_image
    tftpd_container_tag            = var.tftpd_container_tag
    java_debugging_on_rke2         = var.java_debugging_on_rke2
    kubernetes_storage_backend                = var.kubernetes_storage_backend
    kubernetes_storage_class                  = local.kubernetes_storage_class
    local_path_provisioner_path               = var.local_path_provisioner_path
    local_path_provisioner_default_class      = var.local_path_provisioner_default_class
    local_path_provisioner_reclaim_policy     = var.local_path_provisioner_reclaim_policy
    kubernetes_create_static_var_spacewalk_pv = var.kubernetes_create_static_var_spacewalk_pv
    kubernetes_create_static_var_pgsql_pv     = var.kubernetes_create_static_var_pgsql_pv
    kubernetes_var_spacewalk_host_path        = var.kubernetes_var_spacewalk_host_path
    kubernetes_var_pgsql_host_path            = var.kubernetes_var_pgsql_host_path
    kubernetes_scoped_install                 = var.kubernetes_scoped_install
  }, var.additional_grains)
}

output "configuration" {
  value = {
    id                 = length(module.server_kubernetes.configuration["ids"]) > 0 ? module.server_kubernetes.configuration["ids"][0] : null
    hostname           = length(module.server_kubernetes.configuration["hostnames"]) > 0 ? module.server_kubernetes.configuration["hostnames"][0] : null
    username           = var.server_username
    password           = var.server_password
    runtime            = var.runtime
    product_version    = local.product_version
    first_user_present = true
  }
}

// Same as "configuration", but without waiting for the provisioning of the hosts: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = {
    id                 = length(module.server_kubernetes.early_configuration["ids"]) > 0 ? module.server_kubernetes.early_configuration["ids"][0] : null
    hostname           = length(module.server_kubernetes.early_configuration["hostnames"]) > 0 ? module.server_kubernetes.early_configuration["hostnames"][0] : null
    username           = var.server_username
    password           = var.server_password
    runtime            = var.runtime
    product_version    = local.product_version
    first_user_present = true
  }
}
