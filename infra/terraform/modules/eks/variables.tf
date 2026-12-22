variable "cluster_name" { type = string }
variable "cluster_version" {
  type    = string
  default = "1.37"
}
variable "vpc_id" { type = string }
variable "private_subnets" { type = list(string) }
variable "gpu_instance_type" {
  type    = string
  default = "g5.xlarge"
}
variable "gpu_max_size" {
  type    = number
  default = 2
}
variable "tags" {
  type    = map(string)
  default = {}
}
