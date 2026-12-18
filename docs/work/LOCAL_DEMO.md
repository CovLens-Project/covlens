# 로컬에서 시연 상태로 띄우기

팀원이 자기 PC에서 CovLens를 **자료가 이미 들어간 상태**로 띄우는 순서다. 자료를 다시 처리하거나 번역하지 않고, 프로젝트 책임자가 준비한 스냅샷 zip을 그대로 되살린다. Claude Code에 이 문서를 가리키며 맡겨도 된다.

## 받을 것

| 무엇 | 어디서 | 비고 |
| --- | --- | --- |
| 저장소 | `git clone https://github.com/CovLens-Project/covlens` | `main` |
| 스냅샷 zip | 프로젝트 책임자에게서 따로 받음 | DB 덤프 + 올린 원본 파일. 원문과 계정 비밀번호 해시가 들어 있으니 **저장소·공개 장소에 올리지 않는다** |
| bge-m3 모델 폴더 | Hugging Face `BAAI/bge-m3` 저장소의 `onnx/` 폴더(약 2.3GB) | 예: `uvx --from huggingface_hub hf download BAAI/bge-m3 --include "onnx/*" --local-dir <임시 폴더>` 뒤 `onnx/` 안의 파일(`model.onnx`, `model.onnx_data`, `tokenizer.json` 등)을 한 폴더에 둔다. 스냅샷의 검색 색인과 같은 모델이어야 검색 결과가 같다 |
| Anthropic API 키 | 각자 | 점검을 새로 돌릴 때만 쓴다. 결과 화면만 볼 거면 비워 둬도 된다 |

설치할 것: Docker Desktop, [uv](https://docs.astral.sh/uv/), Node.js 20 이상과 pnpm, Python 3.12(uv가 받아 준다).

## 순서

```bash
cd covlens
make install                 # uv sync + pnpm install
(cd backend && uv sync --extra dev --extra embed)   # 로컬에서 bge-m3를 쓰려면 embed도 설치
cp .env.example .env         # 아래 값을 고친다
make up                      # postgres, minio, api, worker (도커)
make migrate
make snapshot-restore SNAPSHOT=~/Downloads/<스냅샷>.zip
```

`.env`에서 고칠 값:

```bash
SEED_OPERATOR_EMAIL=operator@covlens.demo     # 스냅샷 계정과 같은 이메일
SEED_OPERATOR_PASSWORD=<내가 정한 비밀번호>
SEED_REVIEWER_EMAIL=reviewer@covlens.demo
SEED_REVIEWER_PASSWORD=<내가 정한 비밀번호>
LLM_BACKEND=anthropic        # 점검을 새로 돌릴 때. 결과만 볼 거면 fake 그대로
ANTHROPIC_API_KEY=           # 사람이 직접 넣는다. 채팅·커밋에 남기지 않는다
EMBEDDER=bge-m3
BGE_M3_PATH=/models/bge-m3   # 도커 안 경로. 아래 "모델 연결" 참고
```

`snapshot-restore`는 `DATABASE_URL`의 DB를 **통째로 바꾼다**(확인 질문이 나온다). 값은 환경 변수가 먼저고, 없으면 `.env`에서 읽는다. 로컬 MinIO 버킷이 없으면 만든다. 끝에 `SEED_*_PASSWORD`로 두 계정의 비밀번호를 내 값으로 바꾼다. 비밀번호를 비워 두면 스냅샷을 만든 PC의 비밀번호가 남는다.

### 모델 연결

도커의 api·worker가 모델을 읽게 `compose.yml` 옆에 `compose.override.yml`을 만든다(이 파일은 커밋하지 않는다).

```yaml
services:
  api:
    volumes: ["/내/모델/경로/bge-m3:/models/bge-m3:ro"]
  worker:
    volumes: ["/내/모델/경로/bge-m3:/models/bge-m3:ro"]
```

그다음 `make up`을 다시 하면 api·worker가 모델과 새 `.env`로 다시 뜬다.

### 화면

```bash
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 pnpm --filter web dev
```

http://localhost:3000 에서 `operator@covlens.demo`와 `.env`에 넣은 비밀번호로 로그인한다. 검토·승인 화면은 `reviewer@covlens.demo`로 본다.

## 확인

- 대시보드에 자산 두 개(Viking Link, AT Solar)가 보이고, 각 자산 「문서」 탭에 자료가 「처리 완료」로 보인다.
- 점검 이력에 미리 돌려 둔 첫 점검이 발행돼 있다(VL 가용률 80.96%, AT 준공 지연 152일). 발행 상태라 같은 기간을 바로 다시 점검할 수 있다.
- 시나리오 1: VL 자산에 승인 문서(VL-AO-2025-02, 심사용 자료 묶음의 `승인_통지 (가상 자료)` 폴더)를 올리고 다시 점검하면 86.71%가 된다. 새 점검이므로 Anthropic 키와 `LLM_BACKEND=anthropic`이 필요하고 비용이 조금 든다.

## 스냅샷 만들기 (프로젝트 책임자)

자료를 넣고 처리·첫 점검·규칙 승인까지 끝낸 DB에서:

```bash
make snapshot-export OUT=~/Desktop/CovLens_스냅샷_YYYYMMDD.zip
```

zip에는 `db.dump`(pg_dump), `files/`(DB 행이 가리키는 S3 객체와 추출 텍스트), `files.json`(키·sha256·형식), `snapshot.json`(DB 이름, 마이그레이션 판, 커밋)이 들어간다. 되살릴 때는 파일마다 sha256을 먼저 확인하고, 덤프를 넣은 뒤 그 체크아웃의 마이그레이션까지 올린다.

배포 서버에는 같은 zip을 `infra/aws/11-upload-demo.sh <zip>`으로 올리고 EC2에서 `seed.sh snapshot`을 실행한다(`infra/aws/README.md`).

## 문제가 생기면

- `start the compose postgres`: `make up`을 먼저 한다. 도커 없이 쓰려면 PostgreSQL 16 클라이언트(`pg_dump`, `pg_restore`, `psql`)가 PATH에 있어야 한다.
- `checksum mismatch`: zip이 손상됐다. 다시 받는다. 파일 확인을 DB를 바꾸기 전에 하므로 DB와 버킷은 그대로다.
- 문서 화면이 비거나 원문 보기가 실패: `.env`의 `S3_BUCKET`이 MinIO 버킷(`covlens-dev`)인지, 되살리기 로그에 `pushed N objects`가 있는지 본다.
