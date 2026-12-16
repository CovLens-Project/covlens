# infra

운영 배포 구성(02_ARCHITECTURE §7). 구현은 H 트랙(`docs/design/07_WORK_BREAKDOWN.md`).

- `aws/` — ECR, RDS(pgvector), S3(CORS), EC2(역할, 보안 그룹), SSM 파라미터, GitHub OIDC 준비 문서와 스크립트 (H-01)
  (순서와 스크립트: [`aws/README.md`](aws/README.md))
- `compose.prod.yml`, `Caddyfile`, `ec2/` — EC2의 caddy·api·worker 구성과 bge-m3 내려받기 (H-02)
- 배포 워크플로: `.github/workflows/deploy-agent.yml` (H-03)

기반 구축에는 하루 상한을 둔다. 넘으면 SSH 배포 + `.env`로 내려간다(09_DECISIONS D-20).
비밀 값은 이 폴더에 두지 않는다.
