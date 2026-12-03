# StockLab — 주식 전략 백테스트 웹앱

Streamlit 기반의 공개 배포 가능한 주식 백테스트 웹앱 초기 버전입니다.

## 포함 기능
- CSV 업로드 (date/open/high/low/close 필수)
- SOXL 등 종목명, 투자금, 최초 매수금, 추가 매수금, 하락 간격, 개별 익절률 설정
- 원화 투자금과 고정 USD/KRW 환율 적용
- 분할매수 및 매수 회차별 독립 익절
- 매수/매도 거래 내역 및 CSV 다운로드
- 총자산 추이, 현금/주식 평가액, MDD, CAGR
- 동일 시드 Buy & Hold 비교
- 일봉 체결 순서 가정 및 계산 한계 표시

## 로컬 실행
Python 3.10 이상 권장.

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

브라우저에서 `http://localhost:8501` 접속.

## 공개 배포 (Streamlit Community Cloud)
1. GitHub 계정에서 새 Public repository 생성.
2. `app.py`, `requirements.txt`, 이 README를 저장소 최상위에 업로드.
3. https://share.streamlit.io/ 에서 GitHub 계정 연결.
4. 저장소, 브랜치, 메인 파일 `app.py`를 선택해 Deploy.
5. 배포 후 생성된 `*.streamlit.app` 주소를 공유.

공개 저장소에 개인 API 키, 계정 비밀번호, 민감한 데이터는 올리지 마세요.

## CSV 형식
필수 열:
- date
- open
- high
- low
- close

선택 열:
- volume
- vwap
- trades

날짜는 `YYYY-MM-DD` 형식을 권장합니다.

## 중요 계산 가정
- 가격은 액면분할 조정 여부를 데이터 제공처에서 확인해야 합니다.
- 원화 투자금은 입력한 고정 환율로 달러 가격과 환산합니다.
- 소수점 주식 수량을 허용합니다.
- 수수료는 매수/매도 각각 적용합니다.
- 세금, 환전 스프레드, 슬리피지, 배당은 아직 반영하지 않습니다.
- 일봉 OHLC로 장중 체결 순서를 완전히 복원할 수 없습니다. 기본값은 기존 보유분 매도 후 신규 매수, 신규 매수 당일 매도 금지입니다.
- 매수 신호는 직전 매수 체결가격 대비 하락률을 연속 적용합니다.
- 라오어 무한매수법 및 VR 전략은 정확한 공식 규칙을 별도 구현하기 전까지 비교 대상으로 임의 추정하지 않습니다.

## 다음 개발 단계 권장
- 계정/전략 저장 및 사용자별 워크스페이스
- 데이터 API 및 자동 업데이트
- 거래일/배당/액면분할 이벤트 처리
- 세금·환전·슬리피지·체결 모델
- LOC 주문 및 라오어 전략의 검증된 규칙 구현
- 공개 서비스 운영 전 테스트, 모니터링, 이용약관/개인정보 처리방침 검토
