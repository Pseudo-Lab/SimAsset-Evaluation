# Brev에서 Isaac Sim 쓸 때 지킬 규칙

작성: 2026-12-19 (KST) / 결정: 리드 홍주영 / 근거 자료: 김건동님 12/16 Brev L4 시험과 낙하 실습 가이드

Isaac Sim 검사는 GPU가 있는 Brev 인스턴스(빌린 원격 컴퓨터)에서 돌립니다. 인스턴스는 켜져 있는 동안 계속 요금이 나가고, 브라우저 창이나 컨테이너를 닫아도 멈추지 않습니다. 아래 규칙은 비용 사고를 막고, 누가 돌려도 같은 조건에서 결과가 나오게 하려는 것입니다.

이번 기간의 예산과 날짜는 팀 채널 공지를 따릅니다. 이 문서에는 기간과 상관없이 지킬 규칙만 적습니다.

## 1. 실행 환경 고정 [결정] 2026-12-19

| 항목 | 값 |
| --- | --- |
| Isaac Sim | 6.2.0 |
| 컨테이너 이미지 | `nvcr.io/nvidia/isaac-sim:6.2.0@sha256:bcb96e0b87c28ad446a2a6a2f0fdb7d82b9867f18b96a94c796912c61f07337f` |
| 인스턴스 사양 | GCP L4 1장 (VRAM 24 GB), RAM 64 GiB, 디스크 128 GiB, VM Mode |
| 조직 | Brev 조직 `SimAsset-Evaluation` |

- 이미지는 태그(`6.2.0`)가 아니라 digest(이미지 고유 지문)까지 맞춥니다. 같은 태그라도 내용이 바뀔 수 있기 때문입니다.
- 다른 버전이나 다른 GPU로 돌린 결과는 위 조건의 결과와 섞지 않습니다.

## 2. 켜기 전

1. 팀 채널에 인스턴스 이름과 예상 종료 시각을 남깁니다.
2. 종료 시각에 알람을 맞춥니다.
3. 인스턴스는 각자 하나씩 만듭니다. 다른 사람의 인스턴스에서 작업하지 않습니다.
4. 생성 화면의 Cost Breakdown에서 시간당 요금과 "중지 후 재시작 가능" 여부를 확인한 뒤에 Deploy를 한 번만 누릅니다.
5. 예상 비용은 화면 견적의 2배로 잡습니다. 2026-12-16 시험에서 견적 약 $0.56, 실제 청구 $0.96이었습니다.

## 3. 켜 있는 동안

- GPU는 실행할 때만 씁니다. 코드 작성과 디버깅은 각자 노트북에서 합니다. GPU가 없어도 되는 작업(조건 파일, 결과 형식, 지표 계산)은 인스턴스를 켜지 않습니다.
- 영상은 640×480, 시드 0만, 필수 검사 3종(가만히 두기, 낙하, 빗면)만 찍습니다.
- 수치만 필요한 실행은 렌더링을 끕니다(`world.step(render=False)`).
- 새 VM에서 Vulkan 오류(`ERROR_INCOMPATIBLE_DRIVER`, `vkCreateInstance failed`)가 나면 건동님 `brev/L4.md` 절차를 먼저 봅니다. 노션 페이지 "병 모양 용기 낙하 비교 | MuJoCo와 Isaac Sim"의 실습 ZIP 안 `guide/kit/brev/`에 있습니다.

## 4. 끝나면

1. 결과를 내 컴퓨터로 내려받고, 파일이 열리는지 확인합니다. SHA-256으로 전송 전후가 같은지 대조하면 더 안전합니다.
2. Brev Compute에서 Stop을 누르고, 상태가 Stopped로 바뀌었는지 확인합니다.
3. 이틀 이상 쓰지 않을 때는 결과를 GitHub(또는 팀 MinIO)에 올린 뒤 Delete합니다. Stopped 상태에도 저장 비용(L4 128 GiB 기준 시간당 약 $0.03)이 붙습니다.
4. Delete는 VM 안의 파일을 되살릴 수 없습니다. 백업이 확실하지 않으면 Delete하지 않습니다.
5. 채널에 중지 또는 삭제 사실과 결과 위치를 남깁니다.

## 5. 비용 확인

- 리드가 매일 Billing → By Instance와 Compute 목록을 확인합니다.
- 공지 없이 Running 상태인 인스턴스가 있으면 리드가 주인에게 바로 알립니다.
- 예산을 넘겨야 하면 쓰기 전에 리드에게 먼저 알립니다.

## 참고 자료

- 실행 순서와 첫 실행 확인: 건동님 `brev/README.md` (노션 실습 ZIP의 `guide/kit/brev/`)
- [Brev 인스턴스 중지·재시작](https://docs.nvidia.com/brev/concepts/gpu-instances)
- [Isaac Sim 컨테이너 설치와 라이선스](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/install_container.html)
