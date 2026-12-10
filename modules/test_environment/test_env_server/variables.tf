variable "base_configuration" {
  description = "use module.base.configuration"
}

variable "name" {
  description = "hostname, without the domain part"
  type        = string
}

variable "mac" {
  description = "MAC address for the VM"
  type        = string
}

variable "image" {
  description = "OS image name, e.g. slemicro55o"
  type        = string
}

variable "use_mirror" {
  description = "whether to configure the mirror grain and mount the mirror"
  default     = true
}

variable "mirror" {
  description = "hostname of a mounted mirror (for server_mounted_mirror)"
  default     = null
}

variable "mirror_nfs_server" {
  description = "whether the mirror serves packages via NFS, set to false to not mount it"
  type        = bool
  default     = true
}

variable "container_registry" {
  description = "where to find the server container images"
  default     = ""
}

variable "container_image" {
  description = "server container image name"
  default     = ""
}

variable "additional_repos" {
  description = "extra repositories in the form {label = url}"
  default     = {}
}

variable "ssh_key_path" {
  description = "path of additional pub ssh key for VM access"
  default     = null
}

variable "memory" {
  description = "memory for server"
  default     = 16384
}

variable "vcpu" {
  description = "number of vcpus for server"
  default     = 8
}

variable "repository_disk_size" {
  description = "repository disk size"
  default     = 3072
}

variable "database_disk_size" {
  description = "database disk size"
  default     = 300
}

variable "deploy_coco_attestation" {
  description = "Add the coco attestation replica to the deployment."
  default     = true
}

variable "main_disk_size" {
  description = "Size of main disk, defined in GiB"
  default     = 100
}

variable "disable_auto_bootstrap" {
  description = "disable the default bootstrap mgr-create-bootstrap-repo call after product synchronization"
  default     = true
}

variable "disable_auto_channel_sync" {
  description = "disable automatic channel synchronization after product synchronization"
  default     = true
}

variable "use_os_released_updates" {
  description = "Apply all updates from SUSE Linux Enterprise repos"
  default     = true
}

variable "deploy_saline" {
  description = "Add the saline replica to the deployment."
  default     = true
}

variable "deploy_hub_api" {
  description = "Add the hub-xmlrpc API container."
  default     = true
}

variable "skip_server_install" {
  description = "Do not install and configure the server container; only prepare the host (podman, mgradm, mgradm.yaml). Used when the Uyuni testsuite performs the installation itself."
  type        = bool
  default     = false
}

variable "settings" {
  description = "Optional per-host overrides: the host entry of environment_configuration. Same keys for the podman and the rke2 module (container_tag, container_registry, ...); a key left out uses the default"
  type        = any
  default     = {}
}

variable "runtime" {
  description = "podman or rke2: picks the containerized or the kubernetes module"
  type        = string
  default     = "podman"
}
