output "ip" {
  description = "고정 IP — DuckDNS와 ODsay에 등록한다"
  value       = aws_eip.server.public_ip
}

output "bucket" {
  value = aws_s3_bucket.backup.bucket
}
