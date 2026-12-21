# 연구실 모바일 웹앱 (코드)

NFC 태그로 출근을 기록하고, 일정·장비 예약·업무·공지사항·주문 요청·예산을 휴대폰에서 보는 웹앱입니다.
장비 예약·공지사항·주문 요청은 휴대폰에서 만들고 고칠 수도 있습니다. 서버는 Cloudflare Worker + D1 하나입니다.

```
server/      서버 규칙 (파일별 원본, .gs). 고칠 때는 여기를 고친다.
worker/      Cloudflare Worker: server/*.gs를 그대로 실행 (tools/bundle-worker.js → src/server.gen.js),
             src/gas.js = 시트·캐시·메일·캘린더를 D1로 흉내, src/google.js = 로그인·Gmail·캘린더, src/desk.js = 데스크톱 문.
             schema.sql = D1 표. npm test = Worker 테스트 (node:sqlite로 D1 흉내).
web/         화면 (index.html, css/, js/). Worker가 같은 주소에서 낸다. 키·파일 ID·개인정보 없음.
tests/       node tests/run.js  — 서버 규칙 테스트 (가짜 데이터, 구글 서비스 흉내). sample.js = 가짜 연구실.
tools/       bundle-worker.js
```

## 로컬에서 돌려 보기
```
cd worker && npm install
npx wrangler d1 execute lab --local --file schema.sql
node tools/to-sql.mjs --sample > /tmp/sample.sql && npx wrangler d1 execute lab --local --file /tmp/sample.sql
npx wrangler dev --port 8790      # http://localhost:8790  (.dev.vars: DEV_GOOGLE_EMAIL = 가짜 Google 버튼, DEV_DESK_EMAIL = 데스크톱 시험)
```
`.dev.vars`의 시험용 값은 주소가 localhost일 때만 쓰입니다.

## 서버 값 (Worker 비밀 값: `npx wrangler secret put 이름`)
| 이름 | 값 |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | 웹 애플리케이션용 OAuth 클라이언트 |
| `DESKTOP_CLIENT_ID` | 데스크톱 앱의 OAuth 클라이언트 ID (쉼표로 여럿) |
| `OWNER_EMAIL` | 연구실 주인 계정. 메일을 보내고 캘린더를 읽는 계정. `/admin/google`에서 한 번 연결 |

D1 `props` 표: `ENTRY_SECRET`(자동), `SDM_KEY`, `SDM_MAC_KEY`(태그 열쇠, 사용자가 직접 넣음), `ALLOW_PLAIN_TAP`(`1` = 서명 없는 태그 주소 허용).

## 동작 요약
- 요청: `POST /api` (JSON 본문 `{action, device, key, member, …}`) → `{ok, …}`. 데스크톱은 `POST /api/desk` (Google 접근 토큰, 구성원만).
- 로그인: Google 계정 → (처음 보는 계정만) 연구실 비밀번호 → 구성원 고르기. 계정 ↔ 구성원 연결은 웹앱 DB `Google 계정` 탭. 로그인 계정과 메일 주소는 따로(메일은 설정 JSON의 주소로).
  - 고른 구성원의 설정 JSON 이메일과 같은 계정이면 바로 연결. 다른 계정이면 `상태`가 `대기`인 줄로 남고, 매니저(와 `OWNER_EMAIL`)에게 메일이 가요. 매니저가 요약 맨 위 '새 계정 연결'에서 승인(`link.approve`)하거나 거절(`link.reject`, 줄 지움)해요. 대기 중인 계정은 데스크톱 문도 못 써요.
- 비밀번호: 설정 JSON `webapp.pin` (PBKDF2-SHA256, 2000회). Google 계정마다 10분에 5번, 연구실 전체로 30번 틀리면 1시간 막힘(이미 들어온 휴대폰은 그대로).
- 입장 열쇠: `기기ID.버전.구성원(base64url).서명`. 그 구성원으로만 쓸 수 있어요. 데스크톱에서 "계속 열어 두기"를 끄고 바꾸면 버전이 올라가 모두 다시 로그인.
- 매니저: 설정 JSON `members[].manager`. 이메일이 `OWNER_EMAIL`인 구성원(데스크톱 문은 그 계정 자체)도 늘 매니저. 데스크톱이 보낸 설정에서 `members`·`webapp`은 매니저 맥만 바꿀 수 있고(아니면 응답 `kept`에 적고 서버 값 유지), 매니저가 0명이 되는 저장은 거절(409). 맥이 받는 설정과 주간 백업에는 비밀번호 salt·hash(`"server"`로 표시)와 `ENTRY_SECRET`·`SDM_KEY`·`SDM_MAC_KEY`가 빠져요.
- 출근: 태그 URL `?picc=…&cmac=…` → AN12196 방식 검사(카운터 증가 확인, 처음 보는 태그는 서명이 맞으면 `태그` 탭에 자동 등록) → 출근 또는 퇴근.
- 출퇴근 판정 (출퇴근 기록 시트 `설정` 탭: `출근 자동 범위(분)` 60, `어제 퇴근 마감` 08:30, `늦은 퇴근 기준` 03:00):
  - 08:30 전이고 어제 출근이 있으면 어제 퇴근 (단, 오늘 기록이 없고 출근 시간 ±60분 안이면 오늘 출근). 둘 중 화면에서 바꿀 수 있음.
  - 오늘 칸이 비었으면 출근. 출근 시간 +60분까지 다시 찍으면 "이미 출근". 그 뒤에 찍으면 퇴근(바꿀 수 있음), 또 찍으면 더 늦은 시각으로.
  - 칸 모양: `09:02` 또는 `09:02–19:10`. 퇴근이 출근보다 이르면 다음날 새벽 (`09:02–03:40`). 퇴근은 선택.
  - 늦은 퇴근: 다음날 새벽 03:00 이후 퇴근이고 그날과 다음날이 모두 근무 요일이면 다음날 지각을 세지 않음(감안). 주말을 건너 이어지지 않음.
  - 바꾸기(`tap.switch`)는 태그 뒤 10분 안. 1분 안에 같은 사람이 다시 찍으면 같은 답만 돌려줌.
- 쓰기: 요청마다 D1의 탭을 읽어 규칙을 돌리고, 바뀐 탭만 한 번에 씀. 그 사이 같은 탭을 누가 바꿨으면 새 데이터로 다시 실행(탭 버전). 모든 쓰기는 `감사로그`. 남의 항목은 화면에서 한 번 확인.
- 메일: 보낼 메일은 같은 쓰기에 `outbox`로 들어가고 Gmail API로 보냄(실패하면 5분마다 다시, 5번까지).
- 캘린더: 5분마다 연구실 캘린더와 공휴일을 D1에 복사(120일 전 ~ 400일 뒤), 서버는 그 복사본을 읽음.
- 데일리 브리핑 (`server/Briefing.gs`): Cron이 매일 07:00에 사람마다 요약을 계산해서 웹앱 DB의 `데일리 브리핑` 탭에 한 줄씩 덮어써요(기록은 쌓지 않음). 그 뒤 2시간마다 업무·공지·주문·예약·예산 파일의 수정 시각과 캘린더를 비교해서 바뀐 게 있을 때만 다시 만들어요(22시까지).
  - `home`은 오늘 만든 줄이 있으면 그 줄 + 오늘 출근 칸(실시간)으로 답해요. 줄이 없거나 `{live:true}`(요약 탭을 당겨서 새로 고침)이면 원본에서 바로 계산해요.
  - 내가 웹앱에서 무언가 바꾸면(요청 확인, 예약, 공지 열람 …) 다음 확인 때까지 내 요약만 실시간으로 계산해요. 다른 사람은 다음 확인(최대 2시간) 때 반영돼요.
  - `tap` 응답에 `briefing`(내 요약)이 같이 실려서 태그 결과 화면이 곧 그날 브리핑이에요. 퇴근 태그는 내일 미리보기, 매니저(설정 JSON `members[].manager`)는 연구실 오늘(출근 현황·일정·예산·주문·밀린 당번)이 먼저 나와요.
- 홈 화면 위젯 (`web/widget/lab-widget.js`, Scriptable 앱, 작게·중간·크게): 할 일을 먼저 보여 줘요(주문 요청 → 업무 요청 → 오늘 일정 → 장비 예약 → 새 공지). 출근 시각은 날짜 옆에 작게 둬요. `widget` 동작은 `counts`와 종류별 목록(`orders`, `requests`, `events`, `reservations`, `notices`, 각 5개까지)을 돌려주고, 먼저 설치한 위젯을 위한 옛 필드도 그대로 둬요. 웹앱 내 정보 → 홈 화면 위젯에서 이 휴대폰 값이 채워진 스크립트를 복사해요. 글자 규칙은 디자인 시스템 `Widget` 항목.
- 백업: D1 Time Travel(7일) + 데스크톱 앱이 매주 한 번 전체를 `state/d1-backups/`에 받아 둠(4개 보관).

## 복구 (Cloudflare 계정으로)
Cloudflare 계정이 마지막 열쇠예요. 계정에 2단계 인증을 켜 두세요. 아래 SQL은 파일로 저장해서 실행해요(따옴표·`$`가 셸에서 깨지지 않게):
```
cd worker
npx wrangler d1 execute lab --remote -c wrangler.local.jsonc --file /tmp/fix.sql
```
먼저 쉬운 길: `OWNER_EMAIL` 계정은 늘 매니저라서, 그 계정으로 맥(데이터 파일… › 연구실 서버)이나 웹앱에 들어가 새 매니저를 정하거나 연결을 승인하면 돼요. 그게 안 될 때만 SQL을 써요.

1. 구성원을 매니저로 (`이서연` 자리에 이름):
```sql
UPDATE files SET text = json_set(text, '$.members[' || (SELECT key FROM json_each(files.text, '$.members') WHERE json_extract(value, '$.name') = '이서연') || '].manager', json('true')), ver = ver + 1 WHERE id = 'config';
```
2. 대기 중인 연결 보기, 승인하기(`someone@gmail.com` 자리에 계정). 거절은 매니저가 웹앱에서 하거나 줄을 지워요.
```sql
SELECT r.key AS row, json_extract(r.value, '$[0]') AS account, json_extract(r.value, '$[1]') AS name FROM tabs, json_each(tabs.grid, '$.v') AS r WHERE book = 'db' AND tab = 'Google 계정' AND r.value LIKE '%"대기"%';
UPDATE tabs SET grid = json_set(grid, '$.v[' || (SELECT r.key FROM json_each(tabs.grid, '$.v') AS r WHERE json_extract(r.value, '$[0]') = 'someone@gmail.com') || '][' || (SELECT h.key FROM json_each(tabs.grid, '$.v[0]') AS h WHERE h.value = '상태') || ']', ''), ver = ver + 1 WHERE book = 'db' AND tab = 'Google 계정';
```
3. 설정을 바꾸기 전으로 되돌리기: 설정이 바뀔 때마다 바뀌기 전 전체가 `logs`에 남아요(`tab` = `config:<바꾼 사람>`). 목록을 보고 고른 `id`로 되돌려요(되돌린 뒤 맥은 다음 동기화 때 새 설정을 받아요).
```sql
SELECT id, tab, at FROM logs WHERE book = 'files' AND tab LIKE 'config:%' ORDER BY id DESC LIMIT 10;
UPDATE files SET text = (SELECT row FROM logs WHERE id = 123), ver = ver + 1 WHERE id = 'config';
```
4. 입장 열쇠 비밀(`ENTRY_SECRET`)이 샜을 때: 지우면 서버가 새로 만들고, 모든 휴대폰이 Google 로그인을 한 번 다시 해요(연결은 남아서 비밀번호는 안 물어요). 위젯 스크립트도 다시 복사.
```sql
DELETE FROM props WHERE k = 'ENTRY_SECRET';
```
5. 마지막 수단: D1 Time Travel(7일)로 DB 전체를 그 시각으로. 그 뒤의 모든 기록(출퇴근·예약 등)도 함께 되돌아가요.
```
npx wrangler d1 time-travel info lab -c wrangler.local.jsonc
npx wrangler d1 time-travel restore lab -c wrangler.local.jsonc --timestamp=2026-12-21T09:00:00+09:00
```
위 1–4의 SQL은 `schema.sql`로 만든 로컬 DB에서 확인했어요.

## 시험
- `node tests/run.js` (서버 규칙), `cd worker && npm test` (Worker: D1 쓰기·충돌·로그인·메일·데스크톱 요청).
