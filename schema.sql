-- 历次任务的原始快照保留在 results，视图随采集事务自动更新。
CREATE INDEX IF NOT EXISTS results_by_job ON results(uid, run DESC);
CREATE INDEX IF NOT EXISTS results_by_salary ON results(salary_max_k);
CREATE INDEX IF NOT EXISTS results_by_city ON results(json_extract(job, '$.cityName'));

-- 任务 0 为本地导入。面板任务编号递增，重复时采用最后一次成功保存的版本。
CREATE VIEW IF NOT EXISTS latest_results AS
    SELECT r.uid, r.run, r.job, r.rowid AS position,
           grouped.first_run, grouped.seen_count
      FROM results AS r
      JOIN (
          SELECT uid, MAX(run) AS run, MIN(run) AS first_run, COUNT(*) AS seen_count
            FROM results
           GROUP BY uid
      ) AS grouped USING(uid, run);

CREATE VIEW IF NOT EXISTS job_history AS
    SELECT r.uid AS job_id,
           json_extract(r.job, '$.jobName') AS job_name,
           json_extract(r.job, '$.brandName') AS company,
           json_extract(r.job, '$.cityName') AS city,
           json_extract(r.job, '$.areaDistrict') AS district,
           json_extract(r.job, '$.businessDistrict') AS business_district,
           json_extract(r.job, '$.jobSalary') AS salary,
           r.salary_min_k,
           r.salary_max_k,
           (r.salary_min_k + r.salary_max_k) / 2.0 AS salary_mid_k,
           json_extract(r.job, '$.jobExperience') AS experience,
           json_extract(r.job, '$.jobDegree') AS degree,
           json_extract(r.job, '$.industryName') AS industry,
           json_extract(r.job, '$.scaleName') AS company_size,
           json_extract(r.job, '$.brandStageName') AS funding_stage,
           json_extract(r.job, '$.requiredSkills') AS skills,
           json_extract(r.job, '$.jobDesc') AS description,
           r.run AS run_id, t.started AS run_started, r.saved_at
      FROM results r JOIN runs t ON t.id = r.run;

CREATE VIEW IF NOT EXISTS jobs AS
    SELECT h.*, l.seen_count, first.started AS first_seen, h.run_started AS last_seen,
           EXISTS(SELECT 1 FROM stars s WHERE s.uid = h.job_id) AS is_favorite
      FROM latest_results l
      JOIN job_history h ON h.job_id = l.uid AND h.run_id = l.run
      JOIN runs first ON first.id = l.first_run;

-- 以稳定的职位 ID 保存标记，保留采集原始记录和沟通状态。
CREATE TABLE IF NOT EXISTS application_marks (
    uid TEXT PRIMARY KEY, marked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS match_notes (
    uid TEXT PRIMARY KEY, batch INTEGER NOT NULL, priority INTEGER NOT NULL,
    focus TEXT NOT NULL, reason TEXT NOT NULL, caution TEXT NOT NULL, opener TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS applied_jobs AS
    SELECT j.*, a.marked_at FROM jobs j JOIN application_marks a ON j.job_id=a.uid;
CREATE VIEW IF NOT EXISTS unapplied_jobs AS
    SELECT j.* FROM jobs j WHERE NOT EXISTS
    (SELECT 1 FROM application_marks a WHERE a.uid=j.job_id);

-- 自动投递失败记录只用于避免重复请求，成功状态写入 application_marks。
CREATE TABLE IF NOT EXISTS auto_apply_attempts (
    uid TEXT PRIMARY KEY, status TEXT NOT NULL, attempted_at TEXT NOT NULL
);
