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
  description = "OS image name"
  type        = string
}

variable "container_registry" {
  description = "where to find the proxy container images"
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
  description = "memory for the proxy"
  default     = 4096
}

variable "vcpu" {
  description = "number of vcpus for the proxy, null for the default of the backend"
  default     = null
}

variable "main_disk_size" {
  description = "Size of main disk, defined in GiB"
  default     = 200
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

variable "server_configuration" {
  description = "use module.<SERVER_NAME>.configuration: the server the proxy registers to (hostname, username, password)"
}
