variable "my_ip" {
  description = "SSH를 허용할 내 공인 IPv4 (집 인터넷 IP가 바뀌면 고치고 다시 apply)"
  type        = string
  validation {
    condition     = can(cidrnetmask("${var.my_ip}/32")) && var.my_ip != "0.0.0.0"
    error_message = "IPv4 주소 하나여야 한다 (예: 203.0.113.7)"
  }
}

variable "ssh_public_key" {
  description = "SSH 공개 키 한 줄 (ssh-ed25519 …)"
  type        = string
  validation {
    condition     = startswith(var.ssh_public_key, "ssh-")
    error_message = "공개 키(.pub 파일 내용)를 넣는다. 개인 키를 넣지 않는다"
  }
}

variable "alert_email" {
  description = "크레딧 사용 알림을 받을 메일"
  type        = string
}

variable "budget_start" {
  description = "크레딧을 세기 시작하는 날 — 계정을 만든 날 (예: 2026-12-20_00:00)"
  type        = string
}

variable "budget_end" {
  description = "크레딧이 끝나는 날 — 계정을 만든 날부터 6개월 뒤"
  type        = string
}
