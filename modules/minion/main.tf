locals {
  product_version = var.product_version != null ? var.product_version : var.base_configuration["product_version"]
}

module "minion" {
  source = "../host"

  wait_for                      = var.wait_for

  base_configuration            = var.base_configuration
  name                          = var.name
  quantity                      = var.quantity
  use_os_released_updates       = var.use_os_released_updates
  install_salt_bundle           = var.install_salt_bundle
  additional_repos              = var.additional_repos
  additional_repos_only         = var.additional_repos_only
  additional_packages           = var.additional_packages
  gpg_keys                      = var.gpg_keys
  swap_file_size                = var.swap_file_size
  ssh_key_path                  = var.ssh_key_path
  ipv6                          = var.ipv6
  connect_to_base_network       = true
  connect_to_additional_network = false
  roles                         = var.roles
  disable_firewall              = var.disable_firewall
  product_version               = local.product_version
  grains = merge({
    mirror                 = var.base_configuration["mirror"]
    server                 = var.auto_connect_to_master ? var.server_configuration["hostname"] : null
    auto_connect_to_master = var.auto_connect_to_master
    avahi_reflector        = var.avahi_reflector
    susemanager = {
      activation_key : var.activation_key
    }
    evil_minion_count           = var.evil_minion_count
    evil_minion_slowdown_factor = var.evil_minion_slowdown_factor
    sles_registration_code      = var.sles_registration_code
  }, var.additional_grains)

  image             = var.image
  provider_settings = var.provider_settings
}

output "configuration" {
  value = module.minion.configuration
}

// Same as "configuration", but without waiting for the provisioning of the hosts: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = module.minion.early_configuration
}
