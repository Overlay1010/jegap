# 데모 서버 1대 (docs/v4-design.md 5-0). 상태 파일(terraform.tfstate)은 PC에만 두고 Git에 넣지 않는다
terraform {
  required_version = "~> 1.17"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }
}

provider "aws" {
  region = "ap-northeast-2"
  default_tags { tags = { project = "jegap" } }
}

# ---- 서버 ----
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_key_pair" "me" {
  key_name   = "jegap"
  public_key = var.ssh_public_key
}

resource "aws_security_group" "server" {
  name        = "jegap-server"
  description = "web for everyone, ssh from my ip only"
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = toset(["80", "443"])
  security_group_id = aws_security_group.server.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

# k3s API(6443) · Postgres(5432)는 열지 않는다 — SSH 터널로만 (scripts/remote.sh)
resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.server.id
  cidr_ipv4         = "${var.my_ip}/32"
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.server.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_instance" "server" {
  ami                    = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type          = "m7i-flex.large" # 무료 플랜에서 되는 것 중 8GiB는 이것뿐
  key_name               = aws_key_pair.me.key_name
  vpc_security_group_ids = [aws_security_group.server.id]
  iam_instance_profile   = aws_iam_instance_profile.server.name

  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
  }

  # IMDSv2만. hop 1이면 파드에서는 서버 권한(백업 버킷)을 못 얻는다 — 백업은 파드가 아니라 서버에서 돈다
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  tags = { Name = "jegap" }
  # 새 우분투 이미지가 나왔다고 서버를 지우고 다시 만들지 않게
  lifecycle { ignore_changes = [ami] }
}

# 껐다 켜도 주소가 그대로 (DuckDNS · ODsay에 등록한 IP)
resource "aws_eip" "server" {
  instance = aws_instance.server.id
}

# ---- 백업 버킷 ----
resource "aws_s3_bucket" "backup" {
  bucket_prefix = "jegap-backup-" # 안에 백업이 있으면 destroy가 멈춘다 (force_destroy를 쓰지 않음)
}

resource "aws_s3_bucket_public_access_block" "backup" {
  bucket                  = aws_s3_bucket.backup.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "backup" {
  bucket = aws_s3_bucket.backup.id

  dynamic "rule" {
    for_each = { daily = 7, monthly = 365 } # 개인정보 안내의 보관 기간과 맞물린다 (v4-design 6-6 ④)
    content {
      id     = rule.key
      status = "Enabled"
      filter { prefix = "${rule.key}/" }
      expiration { days = rule.value }
      abort_incomplete_multipart_upload { days_after_initiation = 1 }
    }
  }
}

# 서버는 이 버킷의 세 폴더에 넣기만 한다(snapshots = 달마다 보관하는 공개 자료, 지우지 않는다). 읽기 · 지우기는 못 한다
resource "aws_iam_role" "server" {
  name = "jegap-server"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ec2.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "backup" {
  name = "put-backup"
  role = aws_iam_role.server.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
      Resource = [for d in ["daily", "monthly", "snapshots"] : "${aws_s3_bucket.backup.arn}/${d}/*"]
    }]
  })
}

resource "aws_iam_instance_profile" "server" {
  name = "jegap-server"
  role = aws_iam_role.server.name
}

# ---- 크레딧이 줄어드는 것 알림 ----
# 무료 플랜은 청구하지 않으므로 지출을 막는 장치가 아니라 이전(Oracle)을 시작할 때를 알리는 장치 (5-0)
resource "aws_budgets_budget" "credit" {
  name              = "jegap-credit"
  budget_type       = "COST"
  limit_amount      = "180"
  limit_unit        = "USD"
  time_unit         = "CUSTOM" # 달마다 0부터 다시 세면 받은 크레딧을 얼마나 썼는지 알 수 없다
  time_period_start = var.budget_start
  time_period_end   = var.budget_end
  cost_types { include_credit = false } # 크레딧으로 빠진 금액도 센다

  dynamic "notification" {
    for_each = [50, 80]
    content {
      comparison_operator        = "GREATER_THAN"
      notification_type          = "ACTUAL"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}
