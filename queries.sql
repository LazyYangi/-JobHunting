-- 在项目文件夹执行 sqlite3 -readonly -header -column .panel/jobs.db < queries.sql
-- 每条语句也可以单独在 SQLite 客户端运行。

-- 汇总行数和按职位 ID 合并的重复条数
SELECT COUNT(*) AS unique_jobs, COALESCE(SUM(seen_count),0) AS total_records,
       COALESCE(SUM(seen_count - 1),0) AS merged_records
FROM jobs;

-- 查看最新职位，每个 ID 一行
SELECT job_name, company, city, salary, experience, degree, seen_count, last_seen
FROM jobs ORDER BY run_id DESC, salary_mid_k DESC LIMIT 20;

-- 按城市统计职位数、公司数和月薪区间中点的平均值，单位为千元
SELECT city, COUNT(*) AS jobs, COUNT(DISTINCT company) AS companies,
       ROUND(AVG(salary_mid_k),1) AS avg_salary_k
FROM jobs GROUP BY city ORDER BY jobs DESC;

-- 筛选上海月薪上限至少 20K 的职位，匹配职位名称、技能或描述
SELECT job_name, company, salary, degree, experience
FROM jobs
WHERE city = '上海' AND salary_max_k >= 20
  AND (job_name LIKE '%Python%' OR skills LIKE '%Python%' OR description LIKE '%Python%')
ORDER BY salary_max_k DESC LIMIT 20;

-- 查询重复出现的职位及各次采集的薪资变化
SELECT h.job_id, h.job_name, h.company, h.salary, h.run_id, h.run_started
FROM job_history h JOIN jobs j USING(job_id)
WHERE j.seen_count > 1 ORDER BY h.job_id, h.run_id;

-- 查询已收藏的职位
SELECT job_name, company, city, salary FROM jobs WHERE is_favorite = 1;

-- 本地标记为已投递的职位，marked_at 为标记时间
SELECT job_name, company, city, salary, marked_at FROM applied_jobs ORDER BY marked_at DESC;
