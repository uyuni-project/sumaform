// Server of the test environment: podman (server_containerized) or RKE2 (server_kubernetes), chosen with runtime
module "containerized" {
  source = "../../server_containerized"
  count  = var.runtime == "rke2" ? 0 : 1

  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = {
    mac    = var.mac
    memory = var.memory
    vcpu   = var.vcpu
  }
  runtime            = "podman"
  container_registry = var.container_registry
  container_image    = var.container_image
  main_disk_size     = var.main_disk_size

  repository_disk_size           = var.repository_disk_size
  database_disk_size             = var.database_disk_size
  container_tag                  = try(var.settings.container_tag, "latest")
  beta_enabled                   = false
  use_mirror                     = var.use_mirror
  server_mounted_mirror          = var.use_mirror ? var.mirror : null
  mirror_nfs_server              = var.mirror_nfs_server
  java_debugging                 = true
  auto_accept                    = false
  disable_firewall               = false
  allow_postgres_connections     = false
  skip_changelog_import          = false
  mgr_sync_autologin             = false
  create_sample_channel          = false
  create_sample_activation_key   = false
  create_sample_bootstrap_script = false
  publish_private_ssl_key        = false
  use_os_released_updates        = var.use_os_released_updates
  disable_download_tokens        = false
  large_deployment               = true
  disable_auto_bootstrap         = var.disable_auto_bootstrap
  disable_auto_channel_sync      = var.disable_auto_channel_sync
  ssh_key_path                   = var.ssh_key_path
  from_email                     = "root@suse.de"
  provision                      = true

  deploy_coco_attestation = var.deploy_coco_attestation
  deploy_saline           = var.deploy_saline
  deploy_hub_api          = var.deploy_hub_api

  skip_server_install = var.skip_server_install

  additional_repos = var.additional_repos
}

module "kubernetes" {
  source = "../../server_kubernetes"
  count  = var.runtime == "rke2" ? 1 : 0


  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = {
    mac    = var.mac
    memory = var.memory
    vcpu   = var.vcpu
  }
  runtime            = "rke2"
  container_registry = try(var.settings.container_registry, var.container_registry)
  container_image    = var.container_image
  container_tag      = try(var.settings.container_tag, "latest")
  main_disk_size     = var.main_disk_size

  repository_disk_size      = var.repository_disk_size
  database_disk_size        = var.database_disk_size
  server_mounted_mirror     = var.use_mirror ? var.mirror : null
  java_debugging            = true
  large_deployment          = true
  use_os_released_updates   = var.use_os_released_updates
  disable_auto_bootstrap    = var.disable_auto_bootstrap
  disable_auto_channel_sync = var.disable_auto_channel_sync
  ssh_key_path              = var.ssh_key_path
  from_email                = "root@suse.de"
  provision                 = true

  deploy_coco_attestation = var.deploy_coco_attestation
  deploy_saline           = var.deploy_saline
  deploy_hub_api          = var.deploy_hub_api

  additional_repos = var.additional_repos

  helm_chart_url   = try(var.settings.helm_chart_url, null)
  helm_chart_name  = try(var.settings.helm_chart_name, null)
  server_name      = try(var.settings.server_name, null)
  server_namespace = try(var.settings.server_namespace, null)

  rke2_version           = try(var.settings.rke2_version, null)
  cert_manager_version   = try(var.settings.cert_manager_version, null)
  cert_manager_namespace = try(var.settings.cert_manager_namespace, null)
  use_devel_oci          = try(var.settings.use_devel_oci, null)
  scc_slmicro_pass       = try(var.settings.scc_slmicro_pass, null)
  java_debugging_on_rke2 = try(var.settings.java_debugging_on_rke2, null)

  kubernetes_storage_backend                = try(var.settings.kubernetes_storage_backend, null)
  kubernetes_storage_class                  = try(var.settings.kubernetes_storage_class, null)
  local_path_provisioner_path               = try(var.settings.local_path_provisioner_path, null)
  local_path_provisioner_default_class      = try(var.settings.local_path_provisioner_default_class, null)
  local_path_provisioner_reclaim_policy     = try(var.settings.local_path_provisioner_reclaim_policy, null)
  kubernetes_create_static_var_spacewalk_pv = try(var.settings.kubernetes_create_static_var_spacewalk_pv, null)
  kubernetes_create_static_var_pgsql_pv     = try(var.settings.kubernetes_create_static_var_pgsql_pv, null)
  kubernetes_var_spacewalk_host_path        = try(var.settings.kubernetes_var_spacewalk_host_path, null)
  kubernetes_var_pgsql_host_path            = try(var.settings.kubernetes_var_pgsql_host_path, null)
}

output "configuration" {
  value = var.runtime == "rke2" ? module.kubernetes[0].configuration : module.containerized[0].configuration
}

// Same as "configuration", but without waiting for the provisioning of the host: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = var.runtime == "rke2" ? module.kubernetes[0].early_configuration : module.containerized[0].early_configuration
}

// Was module server_containerized of the wrapper test_env_server_containerized, now called directly
moved {
  from = module.server_containerized
  to   = module.containerized[0]
}
