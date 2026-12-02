-- 서빙 스키마 (설계 v4-design 3-2). 쓰기 = 파이프라인, 읽기 = analysis API.
-- 로컬 끝단 연결(5-10 순서 2)에 필요한 표만 만든다. pipeline_runs · monitoring_monthly · llm_daily는 ② · ④에서 추가.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE SCHEMA IF NOT EXISTS serving;

CREATE TABLE IF NOT EXISTS serving.model_version (
    version        text PRIMARY KEY,          -- YYYY-MM
    confirmed_month text NOT NULL,            -- 학습 확정월 (m-2)
    train_rows     integer NOT NULL,
    model_file     text NOT NULL,
    published_at   timestamptz NOT NULL DEFAULT now(),
    note           text
);

CREATE TABLE IF NOT EXISTS serving.serving_current (
    id        boolean PRIMARY KEY DEFAULT true CHECK (id),   -- 1행
    version   text NOT NULL REFERENCES serving.model_version,
    base_date date NOT NULL                                   -- 현재 공개 판의 기준일 (금요일 또는 1일)
);

CREATE TABLE IF NOT EXISTS serving.complex (
    complex_id     text PRIMARY KEY,          -- 국토부 단지일련번호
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

-- API 계정: 읽기 + 이벤트 두 표 쓰기만 (5-3). 비밀번호는 serving.apply_schema가 환경 변수 JEGAP_API_DB_PASSWORD로 넣는다
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'jegap_api') THEN CREATE ROLE jegap_api LOGIN; END IF;
END $$;
GRANT USAGE ON SCHEMA serving TO jegap_api;
GRANT SELECT ON ALL TABLES IN SCHEMA serving TO jegap_api;
GRANT INSERT, UPDATE ON serving.events_daily, serving.judgment_events TO jegap_api;
