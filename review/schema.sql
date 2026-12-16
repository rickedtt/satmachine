CREATE TABLE candidate_sources(candidate_id INTEGER,source_url TEXT,source_title TEXT,evidence TEXT,checked_utc TEXT,PRIMARY KEY(candidate_id,source_url));
CREATE TABLE event_candidates(id INTEGER PRIMARY KEY,satellite TEXT,norad_id INTEGER,start_utc TEXT,end_utc TEXT,frequency_hz INTEGER,mode TEXT,date_text TEXT,warnings TEXT,evidence TEXT,source_url TEXT,source_title TEXT,fingerprint TEXT UNIQUE,status TEXT DEFAULT 'pending',discovered_utc TEXT,updated_utc TEXT,approved_event_id INTEGER);
CREATE TABLE events (
          id INTEGER PRIMARY KEY,
          satellite TEXT NOT NULL,
          norad_id INTEGER NOT NULL,
          start_utc TEXT NOT NULL,
          end_utc TEXT NOT NULL,
          frequency_hz INTEGER NOT NULL,
          modulation TEXT NOT NULL DEFAULT 'NFM',
          bandwidth_hz INTEGER NOT NULL DEFAULT 20000,
          sstv_mode TEXT,
          cadence_seconds INTEGER,
          status TEXT NOT NULL DEFAULT 'active',
          source_url TEXT NOT NULL,
          source_title TEXT,
          source_checked_utc TEXT NOT NULL,
          notes TEXT,
          UNIQUE(norad_id, start_utc, end_utc, source_url)
        );
CREATE TABLE orbital_checks(norad_id INTEGER PRIMARY KEY,checked_utc TEXT,outcome TEXT,detail TEXT);
CREATE TABLE pass_attempts(pass_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,last_attempt_utc TEXT,error TEXT);
CREATE TABLE passes (
          id INTEGER PRIMARY KEY,
          event_id INTEGER NOT NULL REFERENCES events(id),
          aos_utc TEXT NOT NULL,
          tca_utc TEXT NOT NULL,
          los_utc TEXT NOT NULL,
          max_elevation_deg REAL NOT NULL,
          record_start_utc TEXT NOT NULL,
          record_end_utc TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'scheduled',
          archive_path TEXT,
          UNIQUE(event_id, aos_utc)
        );
CREATE TABLE preset_selection(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT);
CREATE TABLE receiver_control(id INTEGER PRIMARY KEY CHECK(id=1),norad_id INTEGER,frequency_hz INTEGER,satellite TEXT,mode TEXT,updated_utc TEXT);
CREATE TABLE receiver_setup(id INTEGER PRIMARY KEY CHECK(id=1),norad_id INTEGER,frequency_hz INTEGER,satellite TEXT,mode TEXT,updated_utc TEXT);
CREATE TABLE source_checks (
          id INTEGER PRIMARY KEY,
          checked_utc TEXT NOT NULL,
          url TEXT NOT NULL,
          outcome TEXT NOT NULL,
          detail TEXT
        );
CREATE TABLE tle (
          norad_id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          line1 TEXT NOT NULL,
          line2 TEXT NOT NULL,
          fetched_utc TEXT NOT NULL,
          source_url TEXT NOT NULL
        );
