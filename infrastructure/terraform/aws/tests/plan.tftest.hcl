# 계정 없이 도는 시험: terraform test (가짜 AWS)
mock_provider "aws" {}

variables {
  my_ip          = "203.0.113.7"
  ssh_public_key = "ssh-ed25519 AAAA test"
  alert_email    = "me@example.com"
  budget_start   = "2026-12-20_00:00"
  budget_end     = "2027-06-20_00:00"
}

run "server" {
  command = plan

  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.web : r.from_port]) == toset([80, 443]) && alltrue([for r in aws_vpc_security_group_ingress_rule.web : r.from_port == r.to_port])
    error_message = "모두에게 여는 포트는 80 · 443만"
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == "203.0.113.7/32" && aws_vpc_security_group_ingress_rule.ssh.to_port == 22
    error_message = "SSH는 내 IP만"
  }
  assert {
    condition     = aws_instance.server.instance_type == "m7i-flex.large" && aws_instance.server.metadata_options[0].http_tokens == "required" && aws_instance.server.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "무료 플랜 서버 종류 · 파드가 서버 권한을 못 얻음"
  }
  assert {
    condition     = aws_instance.server.root_block_device[0].encrypted
    error_message = "디스크 암호화"
  }
  assert {
    condition     = { for r in aws_s3_bucket_lifecycle_configuration.backup.rule : r.id => r.expiration[0].days } == { daily = 7, monthly = 365 }
    error_message = "백업 보관: 매일 7일 · 매달 365일"
  }
  assert {
    condition     = !aws_budgets_budget.credit.cost_types[0].include_credit
    error_message = "크레딧으로 낸 금액도 세야 알림이 온다"
  }
}

run "ssh_never_open_to_all" {
  command         = plan
  variables { my_ip = "0.0.0.0" }
  expect_failures = [var.my_ip]
}

run "private_key_refused" {
  command         = plan
  variables { ssh_public_key = "-----BEGIN OPENSSH PRIVATE KEY-----" }
  expect_failures = [var.ssh_public_key]
}
