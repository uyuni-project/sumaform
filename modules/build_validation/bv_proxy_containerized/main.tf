module "proxy_containerized" {
  source = "../../proxy_containerized"

  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = {
    mac    = var.mac
    memory = 4096
  }
  runtime              = "podman"
  container_registry   = var.container_registry
  container_tag        = "latest"
  auto_configure       = false
  ssh_key_path         = var.ssh_key_path
  provision            = true

  additional_repos = var.additional_repos
}

output "configuration" {
  value = module.proxy_containerized.configuration
}

// Same as "configuration", but without waiting for the provisioning of the host: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = module.proxy_containerized.early_configuration
}
