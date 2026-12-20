# zipstage-check

배포할 ZIP과 배포용 폴더를 비교합니다. 누락된 라이선스, 잘못 들어간 로그, 크기만 같은 이전 버전 파일을 찾습니다. 서로 다른 경로에 같은 내용이 여러 번 들어갔는지도 확인할 수 있습니다. Python 3.11 이상에서 외부 패키지 없이 실행됩니다.

[English](README.md) · [기여 방법](CONTRIBUTING.md) · [MIT 라이선스](LICENSE)

## 사용법

소스 폴더에서 `python demo.py`를 실행하면 임시 예제로 정상 배포본과 오류가 있는 배포본을 비교합니다. 실제 배포본에는 아래 명령을 사용합니다. ZIP은 배포용 폴더 밖에 둡니다.

```powershell
python zipstage_check.py verify release.zip dist
python zipstage_check.py verify release.zip dist --prefix my-app --json
python zipstage_check.py duplicates release.zip
```

- `verify`는 숨김 파일을 포함한 파일 경로와 내용을 대조합니다. `missing`은 누락, `extra`는 예상하지 않은 파일, `changed`는 내용이 다른 파일입니다. 모두 같으면 종료 코드 0, 차이가 있으면 1입니다.
- `--prefix my-app`을 지정하면 `dist/LICENSE`가 ZIP 안에서 `my-app/LICENSE`여야 합니다. 지정한 폴더 밖의 파일도 검사합니다.
- `duplicates`는 내용이 같은 빈 파일 이외의 파일을 묶습니다. `redundant_bytes`는 한 벌씩 남겼을 때 중복된 원본 바이트 합계입니다. 압축 후 절감량은 달라집니다. 시간대 별칭처럼 필요한 중복도 있으니 경로를 확인하세요. `--fail-on-duplicates`를 붙이면 중복이 있을 때 종료 코드 1을 반환합니다.
- 두 명령 모두 `--json`을 지원합니다. 잘못된 입력이나 읽기 오류로 검사를 완료하지 못하면 종료 코드는 2입니다.

## 검사 범위

직접 만든 배포본을 대상으로 사용합니다. 파일을 압축 해제해 디스크에 쓰거나 원본을 변경하지 않습니다. 빈 폴더, 날짜, 권한은 비교에서 제외합니다. 대소문자와 유니코드 표기를 구분합니다. 빈 배포용 폴더, 모호한 경로, 같은 경로의 복수 항목, 링크, 암호화된 항목은 거부합니다.

중복 검사는 ZIP의 메타데이터가 올바르다고 가정하며 일부 파일의 내용은 읽지 않습니다. 파일 전체의 무결성을 보증하지 않습니다. 압축 해제량이나 처리 시간에 상한이 없습니다. 검사 중에는 원본이 바뀌지 않아야 합니다. 공개 로그에 파일 이름이 포함될 수 있습니다.
