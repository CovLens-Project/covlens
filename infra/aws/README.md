# AWS 준비 (H-01)

운영 배포 기반을 AWS에 만드는 순서다. 구성은 `docs/design/02_ARCHITECTURE.md` 7절 그대로이고(서울 리전), 이 문서는 사람이 위에서부터 따라 하면 끝나도록 적었다. 스크립트는 `infra/aws/*.sh`이며 AWS를 실제로 부르므로 **사람이 자기 터미널에서 실행한다.**

| 만드는 것 | 스크립트 |
| --- | --- |
| ECR 저장소 `covlens-agent` | `01-ecr.sh` |
| S3 버킷(퍼블릭 차단, SSE-S3, 버전 관리 끔, CORS) | `02-s3.sh` |
| 보안 그룹 2개(EC2: 443·80만, RDS: EC2에서 5432만) | `03-network.sh` |
| RDS PostgreSQL 16(단일 AZ, db.t4g.small, 비공개)과 `DATABASE_URL` | `04-rds.sh` |
| SSM SecureString `JWT_SECRET`, `ANTHROPIC_API_KEY` | `05-ssm-params.sh`, `put-anthropic-key.sh` |
| EC2 역할과 인스턴스 프로파일(RDS 접속, S3, SSM, ECR) | `06-ec2-role.sh` |
| EC2 한 대(SSH 없음)와 탄력적 IP | `07-ec2.sh` |
| GitHub OIDC 공급자와 배포 역할(`main` 브랜치만) | `08-github-oidc.sh` |
| SSM 일반 설정(버킷, 도메인, CORS, 시작 계정 이메일)과 시작 계정 비밀번호 | `09-ssm-config.sh` |
| bge-m3 모델을 S3 `models/bge-m3/`에 올리기 | `10-upload-model.sh <모델 폴더>` |
| 미리 넣을 자료 묶음을 S3 `seed/demo/`에 올리기 | `11-upload-demo.sh <demo_manifest.yaml이 있는 폴더>` |

EC2에서 도는 Compose 파일, Caddyfile, 배포 스크립트는 `infra/compose.prod.yml`, `infra/Caddyfile`, `infra/ec2/`(H-02), 배포 워크플로는 `.github/workflows/deploy-agent.yml`(H-03)이다.

기반 구축에는 **하루 상한**이 있다(`09_DECISIONS` D-20). 막혀서 하루를 넘기면 아래 "하루를 넘기면"으로 내려간다.

## 0. 준비물

- AWS CLI v2와 관리자에 가까운 권한이 있는 프로필(IAM, EC2, RDS, S3, ECR, SSM 생성 권한). 로그인은 `aws configure sso` 등 평소 방식대로 하고 `export AWS_PROFILE=<프로필>`을 해 둔다. 자격 증명을 이 저장소나 채팅에 붙이지 않는다.
- `bash`, `sed`, `od`(대부분 기본 설치). 스크립트는 `openssl`이 필요 없다.
- API 주소. 도메인이 없으면 탄력적 IP로 정해지는 `<IP의 점을 줄표로>.sslip.io`(예 `3-35-1-2.sslip.io`)를 쓴다. DNS 작업 없이 Caddy가 이 이름으로 인증서를 받는다. 도메인이 있으면 하위 도메인(예 `api.example.com`)과 DNS를 고칠 권한.
- Vercel 프로젝트의 운영 도메인과 미리보기 도메인 패턴.
- 서울 리전에 기본 VPC가 있어야 한다(NAT 게이트웨이·ALB는 쓰지 않는다). 확인: `aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text`

## 1. 설정 파일 만들기

```bash
cd infra/aws
cp config.example.sh config.sh     # config.sh는 .gitignore에 있다
$EDITOR config.sh
```

바꿀 값: `S3_BUCKET`(전 세계에서 유일해야 함), `API_DOMAIN`(sslip.io를 쓰면 07 전에는 임시 값을 두고 07 뒤에 고친다), `API_ORIGINS`(백엔드 CORS에 넣을 화면 주소), `SEED_OPERATOR_EMAIL`·`SEED_REVIEWER_EMAIL`(시작 계정), `VERCEL_ORIGINS`(공백으로 구분한 `https://` 출처. 미리보기는 호스트 안에 `*` 하나까지 허용, `*` 단독은 스크립트가 거부), `EXPECTED_ACCOUNT_ID`(권장: 잘못된 계정에서 실행하는 것을 막는다). 나머지는 설계 기본값이다. `config.sh`에는 비밀 값을 넣지 않는다.

먼저 연습으로 실행할 명령만 보려면 `DRY_RUN=1 ./01-ecr.sh`처럼 돌린다. AWS를 부르지 않고 `+ aws ...` 줄만 출력한다(비밀 값은 `<stdin, secret fields hidden>`로 가려진다).

## 2. 스크립트 실행

모두 `infra/aws`에서, 번호 순서대로 실행한다. 각 스크립트는 멱등이라 이미 있는 것은 "already exists"로 알리고 건너뛰므로 중간에 실패하면 고친 뒤 같은 스크립트를 다시 돌리면 된다.

```bash
./01-ecr.sh
./02-s3.sh
./03-network.sh
./04-rds.sh          # RDS가 만들어질 때까지 기다린다(몇 분~십몇 분)
./05-ssm-params.sh
./put-anthropic-key.sh   # 3절. 사람이 직접 입력
./06-ec2-role.sh
./07-ec2.sh          # 끝에 탄력적 IP를 출력한다 (sslip.io면 config.sh의 API_DOMAIN을 여기서 고친다)
./08-github-oidc.sh  # 끝에 AWS_ROLE_ARN, EC2_INSTANCE_ID 값을 출력한다
./09-ssm-config.sh   # API_DOMAIN을 바꾸면 다시 돌린다
./10-upload-model.sh <bge-m3 ONNX 폴더>
./11-upload-demo.sh <미리 넣을 자료 폴더>   # 선택
```

09는 비밀이 아닌 설정을 String으로, 시작 계정 비밀번호 두 개를 처음 한 번만 무작위 SecureString으로 넣는다. 비밀번호를 보려면 `aws ssm get-parameter --name /covlens/prod/SEED_OPERATOR_PASSWORD --with-decryption --query Parameter.Value --output text`.

### 확인 명령

| 단계 | 확인 |
| --- | --- |
| 01 | `aws ecr describe-repositories --repository-names covlens-agent --query 'repositories[0].repositoryUri' --output text` |
| 02 | `aws s3api get-public-access-block --bucket <버킷>` 네 값이 모두 `true`. `aws s3api get-bucket-cors --bucket <버킷>`에 허용 출처 목록만 있고 `*` 단독이 없음. `aws s3api get-bucket-versioning --bucket <버킷>`이 비어 있음 |
| 03 | `aws ec2 describe-security-groups --filters Name=group-name,Values=covlens-ec2,covlens-rds --query 'SecurityGroups[].[GroupName,IpPermissions]'` EC2는 443·80뿐(22 없음), RDS는 5432와 EC2 보안 그룹 ID뿐 |
| 04 | `aws rds describe-db-instances --db-instance-identifier covlens-db --query 'DBInstances[0].[DBInstanceStatus,PubliclyAccessible,MultiAZ]'` → `available false false` |
| 05 | `aws ssm describe-parameters --parameter-filters Key=Path,Values=/covlens/prod --query 'Parameters[].[Name,Type]'` → 세 개 모두 `SecureString`(값은 보이지 않는다) |
| 06 | `aws iam get-role --role-name covlens-ec2-role --query Role.RoleName` |
| 07 | `aws ssm describe-instance-information --query 'InstanceInformationList[].InstanceId'`에 인스턴스가 보인다(등록에 몇 분). `aws ec2 describe-instances --filters Name=tag:Name,Values=covlens-ec2 --query 'Reservations[].Instances[].MetadataOptions.HttpTokens'` → `required` |
| 08 | `aws iam get-role --role-name covlens-github-deploy --query Role.AssumeRolePolicyDocument`에 `repo:CovLens-Project/covlens:ref:refs/heads/main`만 있다 |
| 09 | `aws ssm get-parameters-by-path --path /covlens/prod --query 'Parameters[].[Name,Type]'`에 `API_DOMAIN`, `CORS_ALLOW_ORIGINS`, `S3_BUCKET`이 보인다 |
| 10 | `aws s3 ls s3://<버킷>/models/bge-m3/`에 `.onnx`와 `tokenizer.json` |

접속은 SSM Session Manager다: `aws ssm start-session --target <인스턴스 ID>`(Session Manager 플러그인 필요). SSH 포트와 키 페어는 없다. 처음 켜진 뒤 `docker --version`, `docker compose version`으로 사용자 데이터(Docker·compose 플러그인 설치)가 끝났는지 본다.

## 3. ANTHROPIC_API_KEY (사람이 직접)

```bash
./put-anthropic-key.sh
```

프롬프트에 키를 붙여 넣는다. 입력은 화면에 보이지 않고(`read -s`), 명령 인자·파일·셸 기록에 남지 않는다. 같은 스크립트로 키를 교체할 수도 있다. **키를 채팅, 저장소, 이슈, 셸 기록(`export KEY=...`, `--value ...`)에 남기지 않는다.** 이 스크립트는 일부러 터미널이 아니면 실행을 거부한다(파이프로 넘기지 않는다).

`DATABASE_URL`과 `JWT_SECRET`은 스크립트가 무작위로 만들어 곧바로 SSM에 넣는다. 사람은 값을 볼 일이 없다. RDS 마스터 비밀번호도 같은 방식이다(RDS 관리형 비밀번호는 Secrets Manager를 쓰므로, 02 문서 7절에 없는 서비스라 쓰지 않았다). `DATABASE_URL`은 `postgresql+psycopg://...?sslmode=require` 형식이다(`settings.py`의 드라이버 접두사, RDS의 TLS 강제).

파라미터 이름은 `/covlens/prod/ANTHROPIC_API_KEY`, `/covlens/prod/DATABASE_URL`, `/covlens/prod/JWT_SECRET`이다. EC2의 `.env`는 컨테이너 시작 때 `aws ssm get-parameters-by-path --path /covlens/prod --with-decryption`으로 채운다(H-02). 기본 키(`aws/ssm`)를 쓰므로 인스턴스 역할에 별도 KMS 권한은 없다.

## 4. 끝난 뒤 설정

1. **DNS.** sslip.io를 쓰면 할 일이 없다. 자기 도메인이면 `07-ec2.sh`가 출력한 탄력적 IP를 `API_DOMAIN`의 **A 레코드**로 등록한다. Caddy가 인증서를 받으려면 첫 배포 전에 전파되어 있어야 한다. 확인: `dig +short <API_DOMAIN>`
2. **GitHub 저장소 변수**(Settings > Secrets and variables > Actions > Variables. 비밀이 아니므로 Variables다):
   - `AWS_ROLE_ARN` = `08-github-oidc.sh`가 출력한 역할 ARN
   - `AWS_REGION` = `ap-northeast-2`
   - `EC2_INSTANCE_ID` = `08-github-oidc.sh`가 출력한 인스턴스 ID
   - `DEPLOY_ENABLED` = `true` (H-02, H-03이 끝난 뒤에 켠다. 켜기 전에는 배포 워크플로가 건너뛴다)
3. **Vercel 환경 변수.** Production과 Preview 모두 `NEXT_PUBLIC_API_BASE_URL` = `https://<API_DOMAIN>`(경로 `/v1`은 붙이지 않는다. 화면이 붙인다). 비밀 값은 넣지 않는다.
4. **백엔드 CORS.** `config.sh`의 `API_ORIGINS`가 09에서 `/covlens/prod/CORS_ALLOW_ORIGINS`로 들어간다. 운영 화면 주소만 넣고 `*`는 쓰지 않는다(`settings.py`가 prod에서 거부). 미리보기 주소에서 실제 API를 쓰려면 그 주소를 하나씩 더한다.
5. **첫 배포와 시작 자료.** `DEPLOY_ENABLED=true`로 둔 뒤 Actions에서 `deploy-agent`를 수동 실행한다. EC2의 `infra/ec2/deploy.sh`가 `.env`를 SSM에서 만들고, 모델을 S3에서 받고, 마이그레이션 뒤 컨테이너를 바꾼다(건강 검사 실패면 이전 이미지로 되돌림). 그다음 SSM으로 시작 계정과 자료를 넣는다.

   ```bash
   aws ssm send-command --instance-ids <인스턴스 ID> --document-name AWS-RunShellScript \
     --parameters 'commands=["bash /opt/covlens/app/seed.sh users","bash /opt/covlens/app/seed.sh demo"]'
   ```

   미리 처리·점검까지 끝낸 상태를 그대로 옮기려면 `demo` 대신 스냅샷을 쓴다(`docs/work/LOCAL_DEMO.md`). 로컬에서 `make snapshot-export`로 만든 zip을 `./11-upload-demo.sh <zip>`으로 올리고 `seed.sh snapshot`을 실행한다. DB를 통째로 바꾸고, 시작 계정 비밀번호는 SSM 값으로 다시 맞춘다.

## 권한 범위 (최소 권한)

정책 JSON은 `policies/`에 있고 `__BUCKET__` 같은 자리표시자를 스크립트가 채운다.

- EC2 역할 `covlens-ec2-role`: `/covlens/prod/*` 파라미터 읽기, 버킷 하나의 목록·객체 읽기·쓰기·삭제, ECR 저장소 하나 pull(로그인 토큰만 `*`), 그리고 AWS 관리형 `AmazonSSMManagedInstanceCore`(Session Manager와 Run Command용). RDS는 IAM 권한이 필요 없다(비밀번호 접속, 접근 통제는 보안 그룹).
- GitHub 배포 역할 `covlens-github-deploy`: 신뢰는 `repo:CovLens-Project/covlens:ref:refs/heads/main`, 대상(`aud`)은 `sts.amazonaws.com`. 권한은 ECR 저장소 하나에 푸시, 이 인스턴스 하나에 `AWS-RunShellScript`로 SSM Run Command, 결과 조회. 인스턴스를 새로 만들면 `08-github-oidc.sh`를 다시 돌려 정책의 인스턴스 ID를 고친다.

## 하루를 넘기면 (D-20)

기반 구축이 하루를 넘기면 OIDC·SSM Run Command를 포기하고 단순한 방법으로 내려간다. GitHub Actions 비밀 값에 배포 전용 SSH 키를 넣어 SSH로 배포하고, EC2의 `.env` 파일에 값을 둔다. 이 경우 EC2 보안 그룹에 22번을 **배포 서버 IP 대역으로만** 임시로 연다. 나중에 이 문서의 방식으로 되돌린다. 결정은 사람이 하고, 바꾼 내용은 `09_DECISIONS.md`에 적는다.

## 정리 (지우는 순서)

정리 스크립트는 만들지 않았다. 실수로 지우는 사고를 막기 위해 직접 하나씩 지운다. 순서(의존하는 것부터):

1. GitHub 변수 `DEPLOY_ENABLED`를 `false`로.
2. EC2: `aws ec2 terminate-instances`, 종료 뒤 탄력적 IP `disassociate-address`/`release-address`.
3. RDS: `aws rds delete-db-instance --db-instance-identifier covlens-db --skip-final-snapshot`(자료를 남기려면 스냅샷을 만든다), 삭제 뒤 `delete-db-subnet-group`.
4. 보안 그룹 `covlens-rds`, 그다음 `covlens-ec2`(`delete-security-group`).
5. IAM: 인스턴스 프로파일에서 역할 제거 후 프로파일 삭제, 두 역할의 인라인·관리형 정책 분리 후 역할 삭제, 다른 곳에서 쓰지 않으면 OIDC 공급자 삭제.
6. SSM: `/covlens/prod` 아래 파라미터 전부(`aws ssm get-parameters-by-path --path /covlens/prod --query 'Parameters[].Name'`로 목록을 본 뒤 `aws ssm delete-parameters --names ...`)
7. S3: 버킷을 비운 뒤(`aws s3 rm s3://<버킷> --recursive`) `aws s3api delete-bucket`.
8. ECR: `aws ecr delete-repository --repository-name covlens-agent --force`
9. DNS A 레코드와 Vercel 변수 제거. 이 키를 더 쓰지 않으면 Anthropic 콘솔에서 폐기.

## 요금

요금은 바뀌므로 적지 않는다. [AWS 요금 계산기](https://calculator.aws/)에서 EC2(t3.large, EBS 60GB), RDS(db.t4g.small 단일 AZ, 20GB), 탄력적 IP, S3, ECR 항목으로 계산한다. 쓰지 않는 동안 EC2와 RDS를 멈추거나 위 순서로 지운다.
