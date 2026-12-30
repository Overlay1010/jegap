-- 서빙 스키마 (설계 v4-design 3-2). 쓰기 = 파이프라인, 읽기 = analysis API.
-- 로컬 끝단 연결(5-10 순서 2)에 필요한 표만 만든다. pipeline_runs · monitoring_monthly · llm_daily는 ② · ④에서 추가.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE SCHEMA IF NOT EXISTS serving;

CREATE TABLE IF NOT EXISTS serving.model_version (
    version        text PRIMARY KEY,          -- YYYY-MM, 오피스텔은 YYYY-MM-officetel
    confirmed_month text NOT NULL,            -- 학습 확정월 (m-2)
    train_rows     integer NOT NULL,
    model_file     text NOT NULL,
    published_at   timestamptz NOT NULL DEFAULT now(),
    note           text
);

-- 유형(kind) = apartment · officetel. 유형마다 판이 하나씩 공개된다 (2026-12-21)
ALTER TABLE serving.model_version ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'apartment';

CREATE TABLE IF NOT EXISTS serving.serving_current (
    kind      text PRIMARY KEY DEFAULT 'apartment',           -- 유형마다 1행
    version   text NOT NULL REFERENCES serving.model_version,
    base_date date NOT NULL                                   -- 현재 공개 판의 기준일 (금요일 또는 1일)
);

DO $$ BEGIN   -- 한 줄뿐이던 표(2026-12-20 전) → 그 줄이 아파트 판이 된다
    IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'serving' AND table_name = 'serving_current' AND column_name = 'id') THEN
        ALTER TABLE serving.serving_current DROP COLUMN id, ADD COLUMN kind text NOT NULL DEFAULT 'apartment', ADD PRIMARY KEY (kind);
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS serving.complex (
    complex_id     text PRIMARY KEY,          -- 국토부 단지일련번호, 오피스텔은 {구 코드}-O{지번 · 이름 해시} (apt_core.officetel.building_id)
    name           text NOT NULL,
    gu             text NOT NULL,
    dong           text NOT NULL,
    address_jibun  text,
    address_road   text,
    lat            double precision,
    lon            double precision,
    households     integer,
    top_floor      integer,
    built_year     integer,
    tags           text NOT NULL,             -- 규칙 태그 (" · " 구분, 21 tag_rules)
    rebuild_stage  text NOT NULL,
    main_complex   boolean NOT NULL,
    station_exit_m double precision,
    elementary_school text,
    elementary_m   double precision
);
-- 배정 초등학교 (학구도, 화면 표시값 — 2026-12-04 추가). 이미 있는 표에도 열을 더한다
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS assigned_school text;      -- 공동통학구역이면 " · "로 두 학교
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS assigned_school_m double precision;
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS school_zone_date date;     -- 학구도 데이터 기준일
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'apartment';
CREATE INDEX IF NOT EXISTS complex_name_trgm ON serving.complex USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS complex_road_trgm ON serving.complex USING gin (address_road gin_trgm_ops);
CREATE INDEX IF NOT EXISTS complex_jibun_trgm ON serving.complex USING gin (address_jibun gin_trgm_ops);

-- 비교해 볼 만한 단지 (1-1, 2026-11-25 추가 — 3-2 표 목록보다 나중에 정해져 따로 둔다)
CREATE TABLE IF NOT EXISTS serving.similar_complex (
    complex_id text NOT NULL REFERENCES serving.complex,
    scope      text NOT NULL CHECK (scope IN ('same_gu', 'seoul')),
    rank       smallint NOT NULL,
    similar_id text NOT NULL REFERENCES serving.complex,
    distance   double precision NOT NULL,
    PRIMARY KEY (complex_id, scope, rank)
);

CREATE TABLE IF NOT EXISTS serving.fair_price (
    version     text NOT NULL REFERENCES serving.model_version,
    base_date   date NOT NULL,
    complex_id  text NOT NULL REFERENCES serving.complex,
    area_m2     numeric(8, 4) NOT NULL,
    floor       smallint NOT NULL,
    fair_price  integer NOT NULL,             -- 만원
    range_low   integer NOT NULL,             -- 적정가 × exp(lo), 만원 (3-2: API에서 다시 계산하지 않음)
    range_high  integer NOT NULL,
    log_lo      double precision NOT NULL,    -- 판정 계산용 (3-3: log(호가/적정가)를 [lo, hi]와 비교)
    log_hi      double precision NOT NULL,
    pred_log    double precision NOT NULL,
    segment_kind text NOT NULL,               -- 범위 구간: 단지(기존/신규) × 가격대 × 흐름
    segment_band text NOT NULL,
    segment_flow text NOT NULL,
    judgeable   boolean NOT NULL,
    reference_reason text NOT NULL,           -- 참고용 사유 (grade.reference_reason, 판정 가능이면 '')
    last_price  double precision,             -- 설명 근거 = 모델 입력 그대로 (6-3 ① · ②)
    last_days   double precision,
    last_floor  double precision,
    index_change double precision,
    last_price_adjusted double precision,
    PRIMARY KEY (version, base_date, complex_id, area_m2, floor)
);

CREATE TABLE IF NOT EXISTS serving.trade (
    trade_key     text PRIMARY KEY,           -- 2-4: 해시(바뀌지 않는 열) + 같은 해시 안 순번
    complex_id    text NOT NULL,
    area_m2       numeric(8, 4) NOT NULL,
    floor         smallint NOT NULL,
    building      text,                       -- 아파트동명
    contract_date date NOT NULL,
    price         integer NOT NULL,           -- 만원
    trade_type    text,                       -- 중개거래 · 직거래 (원본 2021-07 ~ 2021-11은 비어 있음)
    cancelled     boolean NOT NULL,
    cancel_date   date,
    registered_date date,
    first_seen    date NOT NULL
);
ALTER TABLE serving.trade ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'apartment';
CREATE INDEX IF NOT EXISTS trade_complex_area ON serving.trade (complex_id, area_m2, contract_date DESC);

CREATE TABLE IF NOT EXISTS serving.region_flow_weekly (
    week          date NOT NULL,              -- 주(월요일), 공표 = 목요일
    gu            text NOT NULL,
    region        text NOT NULL,              -- 서울 5개 권역
    published     date NOT NULL,
    sale_4w_pct   double precision NOT NULL,
    sale_13w_pct  double precision,
    jeonse_4w_pct double precision,
    rank_4w       smallint NOT NULL,
    top_rising    boolean NOT NULL,
    sale_supply_demand   double precision,
    jeonse_supply_demand double precision,
    PRIMARY KEY (week, gu)
);

CREATE TABLE IF NOT EXISTS serving.policy_event (
    event_id       text PRIMARY KEY,
    announce_date  date,                      -- 비어 있는 행 있음 (P038: 시행일만) → 타임라인은 coalesce(발표일, 시행일)
    effective_date date,
    end_date       date,
    category       text,
    name           text NOT NULL,
    direction      text,
    target_scope   text,
    target_gu      text,
    target_dong    text,
    source_org     text,
    source_url     text,
    verified       boolean NOT NULL
);

-- API가 쓰는 유일한 표 (3-2, 6-6 ④). IP · 대화 내용 · 기기 정보는 넣지 않는다
CREATE TABLE IF NOT EXISTS serving.events_daily (
    day        date NOT NULL,
    kind       text NOT NULL,
    complex_id text NOT NULL DEFAULT '',
    count      integer NOT NULL,
    PRIMARY KEY (day, kind, complex_id)
);

CREATE TABLE IF NOT EXISTS serving.judgment_events (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hour          timestamptz NOT NULL,       -- 시 단위로 자른 시각
    session_id    text NOT NULL,              -- 브라우저 탭 단위 무작위 값 (쿠키 아님)
    complex_id    text NOT NULL,
    area_m2       numeric(8, 4) NOT NULL,
    floor         smallint NOT NULL,
    asking_price  integer NOT NULL,           -- 만원 (12개월 보관 후 월별 집계만, 6-6 ④)
    fair_price    integer NOT NULL,
    range_low     integer NOT NULL,
    range_high    integer NOT NULL,
    judgment      text NOT NULL,
    reference_reason text NOT NULL,
    version       text NOT NULL,
    base_date     date NOT NULL
);
-- 12개월이 지난 판정 원본은 이 집계만 남기고 지운다 (6-6 ④, serving.retire_judgments). 같은 탭 · 같은 호가는 한 건
CREATE TABLE IF NOT EXISTS serving.judgment_monthly (
    month       date NOT NULL,                -- 그달 1일 (한국 시간)
    gu          text NOT NULL,
    price_band  text NOT NULL,                -- 예상 거래가 기준, model_config interval.price_band_억
    judgment    text NOT NULL,
    ratio       numeric(4, 2) NOT NULL,       -- 호가/예상 거래가 (0.01 단위). 0.49 = 0.5 미만, 2.01 = 2 초과 (입력 오류 후보)
    n           integer NOT NULL,
    PRIMARY KEY (month, gu, price_band, judgment, ratio)
);

-- 웹 지도 (docs/web-design.md 5-1, 2026-12-06)
-- 평형 표: 판마다 평형(반올림 ㎡)별 대표 면적 · 층별 예상 거래가 가운데 값. 지도 · 프로필 · 예상 거래가 · 거래 · 판정이 모두 이 표를 읽는다
-- (판을 되돌려도 같은 단지 값이 화면마다 같게 — 거래 표는 판마다 통째로 바뀐다)
CREATE TABLE IF NOT EXISTS serving.area_version (
    version     text NOT NULL REFERENCES serving.model_version,
    base_date   date NOT NULL,
    complex_id  text NOT NULL REFERENCES serving.complex,
    pyeong      smallint NOT NULL,                -- 전용면적 반올림 ㎡
    area_exact  numeric(8, 4) NOT NULL,           -- 대표 면적 = 기준일 전 1년 해제 아닌 거래가 가장 많은 면적 (동률이면 작은 면적)
    members     numeric(8, 4)[] NOT NULL,         -- 이 평형에 묶인 면적들
    n1          integer NOT NULL,                 -- 기준일 전 1년 해제 아닌 거래 수 (평형 합)
    total       integer NOT NULL,                 -- 대표 면적의 층별 예상 거래가 가운데 값, 만원
    judgeable   boolean NOT NULL,
    is_default  boolean NOT NULL,                 -- 첫 화면 평형
    PRIMARY KEY (version, base_date, complex_id, pyeong)
);
-- 학교 좌표 (학교 검색 · 지도 학교 표시). 판마다 통째 교체
CREATE TABLE IF NOT EXISTS serving.school (
    name  text PRIMARY KEY,
    kind  text NOT NULL,
    lat   double precision NOT NULL,
    lon   double precision NOT NULL,
    year  integer NOT NULL
);
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS parking_per_household double precision;  -- 세대당 주차 대수. 자료끼리 어긋나거나 없으면 NULL (facts.parking)
ALTER TABLE serving.area_version ADD COLUMN IF NOT EXISTS supply_m2 double precision;  -- 공급면적. 모르면 NULL (facts.supply)
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS dong_code text;      -- 좌표가 들어가는 법정동 코드 (경계 파일)
-- 경기 · 인천 화면 (2026-12-29). area = seoul · gyeonggi · incheon. 기본값: 배포 도중 예전 갱신 작업이 지역 없이 써도 서울로 들어간다
ALTER TABLE serving.complex ADD COLUMN IF NOT EXISTS index_region text;   -- 집값 지수를 쓴 지역 이름. NULL = 자기 시군구
ALTER TABLE serving.region_flow_weekly ADD COLUMN IF NOT EXISTS area text NOT NULL DEFAULT 'seoul';
ALTER TABLE serving.school ADD COLUMN IF NOT EXISTS area text NOT NULL DEFAULT 'seoul';
DO $$ BEGIN   -- 같은 이름의 학교가 여러 지역에 있다 → 기본 키를 (area, name)으로
    IF (SELECT count(*) FROM information_schema.key_column_usage WHERE table_schema = 'serving' AND table_name = 'school') = 1 THEN
        ALTER TABLE serving.school DROP CONSTRAINT school_pkey, ADD PRIMARY KEY (area, name);
    END IF;
END $$;

-- API 계정: 읽기 + 이벤트 두 표 쓰기만 (5-3). 비밀번호는 serving.apply_schema가 환경 변수 JEGAP_API_DB_PASSWORD로 넣는다
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'jegap_api') THEN CREATE ROLE jegap_api LOGIN; END IF;
END $$;
GRANT USAGE ON SCHEMA serving TO jegap_api;
GRANT SELECT ON ALL TABLES IN SCHEMA serving TO jegap_api;
GRANT INSERT, UPDATE ON serving.events_daily, serving.judgment_events TO jegap_api;

-- AI 상담 (docs/ai-design.md 7장, 2026-12-14): 한도 · 답 저장 · 호출 기록 · 피드백. ai-service 전용 계정 jegap_ai만 쓴다 (serving 권한 없음)
CREATE SCHEMA IF NOT EXISTS ai;
CREATE TABLE IF NOT EXISTS ai.usage_daily (
    day       date NOT NULL,
    key       text NOT NULL,                       -- 'cost' · 'ip:<솔트 해시>' · 'odsay'
    count     integer NOT NULL DEFAULT 0,
    cost_usd  numeric(12, 6) NOT NULL DEFAULT 0,
    PRIMARY KEY (day, key)
);
CREATE TABLE IF NOT EXISTS ai.answer (            -- 같은 판 · 단지 · 평형 · 층 · 비교 단계 · 질문이면 다시 부르지 않는다
    answer_id       bigserial PRIMARY KEY,
    cache_key       text UNIQUE NOT NULL,
    question        text NOT NULL,
    text            text NOT NULL,
    chips           jsonb NOT NULL,
    prompt_version  text NOT NULL,
    model           text NOT NULL,
    trace_id        text,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ai.call (              -- 호출마다 한 줄, 원문 없음
    id                  bigserial PRIMARY KEY,
    at                  timestamptz NOT NULL DEFAULT now(),
    question            text NOT NULL,
    prompt_version      text NOT NULL,
    model               text NOT NULL,
    outcome             text NOT NULL,            -- ok · cached · off_topic · number_mismatch · banned · off_scope · refusal · error · limit · closed(열지 않은 지역)
    cost_usd            numeric(12, 6) NOT NULL DEFAULT 0,
    latency_ms          integer,
    input_tokens        integer,
    output_tokens       integer,
    cache_read_tokens   integer,
    cache_write_tokens  integer
);
CREATE TABLE IF NOT EXISTS ai.feedback (          -- 세션 id 없음
    answer_id  bigint NOT NULL REFERENCES ai.answer,
    vote       smallint NOT NULL CHECK (vote IN (1, -1)),
    at         timestamptz NOT NULL DEFAULT now()
);
-- 하루 요약 (ai-design 7장): (날짜 · prompt_version · 모델 · 질문)별 호출 수 · 비용 · 지연 · 결과별 수 · 좋아요 / 싫어요
CREATE OR REPLACE VIEW ai.daily_summary AS
WITH c AS (
    SELECT (at AT TIME ZONE 'Asia/Seoul')::date AS day, prompt_version, model, question,
           count(*) AS calls, sum(cost_usd) AS cost_usd,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS latency_p50_ms,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS latency_p95_ms,
           count(*) FILTER (WHERE outcome = 'ok') AS ok,
           count(*) FILTER (WHERE outcome = 'cached') AS cached,
           count(*) FILTER (WHERE outcome IN ('number_mismatch', 'banned', 'off_scope')) AS check_failed,
           count(*) FILTER (WHERE outcome IN ('refusal', 'error')) AS failed,
           count(*) FILTER (WHERE outcome = 'limit') AS limited
    FROM ai.call GROUP BY 1, 2, 3, 4
), f AS (
    SELECT (f.at AT TIME ZONE 'Asia/Seoul')::date AS day, a.prompt_version, a.model, a.question,
           count(*) FILTER (WHERE f.vote = 1) AS up, count(*) FILTER (WHERE f.vote = -1) AS down
    FROM ai.feedback f JOIN ai.answer a USING (answer_id) GROUP BY 1, 2, 3, 4
)
SELECT day, prompt_version, model, question,
       coalesce(c.calls, 0) AS calls, coalesce(c.cost_usd, 0) AS cost_usd, c.latency_p50_ms, c.latency_p95_ms,
       coalesce(c.ok, 0) AS ok, coalesce(c.cached, 0) AS cached, coalesce(c.check_failed, 0) AS check_failed,
       coalesce(c.failed, 0) AS failed, coalesce(c.limited, 0) AS limited, coalesce(f.up, 0) AS up, coalesce(f.down, 0) AS down
FROM c FULL JOIN f USING (day, prompt_version, model, question);

DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'jegap_ai') THEN CREATE ROLE jegap_ai LOGIN; END IF;
END $$;
GRANT USAGE ON SCHEMA ai TO jegap_ai;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA ai TO jegap_ai;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA ai TO jegap_ai;
