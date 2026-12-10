variable "base_configuration" {
  description = "use module.base.configuration, see the main.tf example file"
}

variable "name" {
  description = "hostname, without the domain part"
  type        = string
}

variable "product_version" {
  description = "One of: head, head-staging, uyuni-master, uyuni-released"
  type        = string
  default     = null
}

variable "runtime" {
  description = "Where to run the containers."
  default = "rke2"
}

variable "container_registry" {
  description = "Where to find the proxy container images. Uses the released ones per default."
  default = ""
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "httpd_container_image" {
  description = "httpd Proxy container image name. Don't setup for default image."
  default = ""
}

variable "salt_broker_container_image" {
  description = "Salt broker Proxy container image name. Don't setup for default image."
  default = ""
}

variable "squid_container_image" {
  description = "Squid Proxy container image name. Don't setup for default image."
  default = ""
}

variable "ssh_container_image" {
  description = "SSH Proxy container image name. Don't setup for default image."
  default = ""
}

variable "tftpd_container_image" {
  description = "TFTPF Proxy container image name. Don't setup for default image."
  default = ""
}

variable "container_tag" {
  description = "The container image tag to use."
  default = ""
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "helm_chart_url" {
  description = "URL of the helm chart to use. Uses the released one by default."
  default = "oci://registry.suse.de/devel/galaxy/manager/head/charts/suse/multi-linux-manager/5.2"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "helm_chart_name" {
  description = "Name of the helm chart to use. Uses the released one by default."
  default = "proxy-helm"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "proxy_namespace" {
  description = "Kubernetes namespace for the proxy installation."
  type        = string
  default     = "uyuni"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "proxy_name" {
  description = "Name exported for the Kubernetes proxy."
  type        = string
  default     = "uyuni-proxy"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "rke2_version" {
  description = "RKE2 version to install."
  type        = string
  default     = "v1.35.4+rke2r1"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "cert_manager_version" {
  description = "cert-manager version to install."
  type        = string
  default     = "v1.19.2"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "cert_manager_namespace" {
  description = "Kubernetes namespace for cert-manager."
  type        = string
  default     = "cert-manager"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "use_devel_oci" {
  description = "Name of the helm chart to use. Uses the released one by default."
  default = false
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "server_configuration" {
  description = "use module.<SERVER_NAME>.configuration, see README_ADVANCED.md"
  default = {
    hostname = ""
    username = "admin"
    password = "admin"
  }
}

variable "auto_configure" {
  description = "whether to automatically generate the configuration file and setup the pod upon deployment"
  default     = false
}

variable "additional_repos" {
  description = "extra repositories in the form {label = url}, see README_ADVANCED.md"
  default     = {}
}

variable "additional_repos_only" {
  description = "whether to exclusively use additional repos"
  default     = false
}

variable "additional_packages" {
  description = "extra packages to install, see README_ADVANCED.md"
  default     = []
}

variable "install_salt_bundle" {
  description = "use true to install the venv-salt-minion package in the hosts"
  default     = true
}

variable "quantity" {
  description = "number of hosts like this one"
  default     = 1
}

variable "ssh_key_path" {
  description = "path of additional pub ssh key you want to use to access VMs, see README_ADVANCED.md"
  default     = null
}

variable "gpg_keys" {
  description = "salt/ relative paths of gpg keys that you want to add to your VMs, see README_ADVANCED.md"
  default     = []
}

variable "ipv6" {
  description = "IPv6 tuning: enable it, accept the RAs"
  default = {
    enable    = true
    accept_ra = true
  }
}

variable "kubernetes_storage_backend" {
  description = "Storage backend for the Kubernetes server PVCs. local-path installs Rancher's local-path provisioner; external expects an existing StorageClass."
  default     = "local-path"

  validation {
    condition     = contains(["local-path", "external"], var.kubernetes_storage_backend)
    error_message = "kubernetes_storage_backend must be one of: local-path, external."
  }
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "kubernetes_storage_class" {
  description = "StorageClass name used by Kubernetes PVCs. Leave null to use local-path for the local-path backend or the cluster default for the external backend."
  type        = string
  default     = null
}

variable "local_path_provisioner_path" {
  description = "Host path used by Rancher's local-path provisioner for dynamically provisioned volumes."
  default     = "/opt/local-path-provisioner"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "local_path_provisioner_default_class" {
  description = "true to mark the local-path StorageClass as the cluster default when it is installed."
  default     = true
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "local_path_provisioner_reclaim_policy" {
  description = "Reclaim policy for the local-path StorageClass."
  default     = "Delete"
  nullable    = false   # null (e.g. from test_environment) means the default
}

variable "image" {
  description = "Leave default for automatic selection or specify an OS supported by the specified product version"
  default     = "default"
}

variable "provider_settings" {
  description = "Map of provider-specific settings, see the backend-specific README file"
  default     = {}
}

variable "volume_provider_settings" {
  description = "Map of volume-provider-specific settings, see the backend-specific README file"
  default     = {}
}

variable "main_disk_size" {
  description = "Size of main disk, defined in GiB"
  default     = 200
}

variable "repository_disk_size" {
  description = "Size of an aditional disk for /var/spacewalk partition, defined in GiB"
  default     = 0
}

variable "database_disk_size" {
  description = "Size of an additional disk for /var/lib/pgsql partition, defined in GiB"
  default     = 0
}

variable "avahi_reflector" {
  description = "if using avahi, let the daemon be a reflector"
  default     = false
}

variable "additional_grains" {
  description = "custom grain string to be added to this minion's configuration"
  default     = {}
}

variable "use_os_released_updates" {
  description = "Apply all updates from SUSE Linux Enterprise repos"
  default     = true
}

variable "provision" {
  description = "Indicates whether servers should be provisioned or not"
  type        = bool
  default     = true
}

variable "wait_for" {
  description = "Any value: the provisioning of the proxy is only done after it is known, but its VM is created without waiting for it. Typically the configuration of the server, which has to be provisioned first"
  type        = any
  default     = null
}
