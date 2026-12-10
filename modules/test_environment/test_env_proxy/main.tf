// Proxy of the test environment: podman (proxy_containerized) or RKE2 (proxy_kubernetes), chosen with runtime
module "containerized" {
  source = "../../proxy_containerized"
  count  = var.runtime == "rke2" ? 0 : 1

  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = merge({
    mac    = var.mac
    memory = var.memory
  }, var.vcpu != null ? { vcpu = var.vcpu } : {})
  main_disk_size     = var.main_disk_size
  runtime            = "podman"
  container_registry = var.container_registry
  container_tag      = try(var.settings.container_tag, "latest")
  auto_configure     = false
  ssh_key_path       = var.ssh_key_path
  provision          = true

  additional_repos = var.additional_repos
}

module "kubernetes" {
  source = "../../proxy_kubernetes"
  count  = var.runtime == "rke2" ? 1 : 0


  base_configuration = var.base_configuration
  name               = var.name
  image              = var.image
  provider_settings = merge({
    mac    = var.mac
    memory = var.memory
  }, var.vcpu != null ? { vcpu = var.vcpu } : {})
  main_disk_size     = var.main_disk_size
  runtime            = "rke2"
  container_registry = try(var.settings.container_registry, var.container_registry)
  container_tag      = try(var.settings.container_tag, "latest")
  auto_configure     = false
  ssh_key_path       = var.ssh_key_path
  provision          = true

  additional_repos = var.additional_repos

  helm_chart_url  = try(var.settings.helm_chart_url, null)
  helm_chart_name = try(var.settings.helm_chart_name, null)
  proxy_name      = try(var.settings.proxy_name, null)
  proxy_namespace = try(var.settings.proxy_namespace, null)

  rke2_version           = try(var.settings.rke2_version, null)
  cert_manager_version   = try(var.settings.cert_manager_version, null)
  cert_manager_namespace = try(var.settings.cert_manager_namespace, null)
  use_devel_oci          = try(var.settings.use_devel_oci, null)

  server_configuration = var.server_configuration
}

output "configuration" {
  value = var.runtime == "rke2" ? module.kubernetes[0].configuration : module.containerized[0].configuration
}

// Same as "configuration", but without waiting for the provisioning of the host: see backend_modules/libvirt/host/main.tf
output "early_configuration" {
  value = var.runtime == "rke2" ? module.kubernetes[0].early_configuration : module.containerized[0].early_configuration
}

// Was module proxy_containerized of the wrapper test_env_proxy_containerized, now called directly
moved {
  from = module.proxy_containerized
  to   = module.containerized[0]
}
