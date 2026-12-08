module "server_containerized" {
  source = "../../server_containerized"

  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = {
    mac    = var.mac
    memory = var.memory
    vcpu   = var.vcpu
  }
  runtime              = "podman"
  container_registry   = var.container_registry
  container_image      = var.container_image
  main_disk_size       = var.main_disk_size

  repository_disk_size           = var.repository_disk_size
  database_disk_size             = var.database_disk_size
  container_tag                  = "latest"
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

  skip_server_install   = var.skip_server_install

  additional_repos = var.additional_repos
}

output "configuration" {
  value = module.server_containerized.configuration
}

// Same as "configuration", but without waiting for the provisioning of the host: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = module.server_containerized.early_configuration
}
