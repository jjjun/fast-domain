# Issue: TaskLog retention cleanup 繧・Arq cron 縺ｧ螳壽悄螳溯｡後☆繧・
## 繧ｹ繝・・繧ｿ繧ｹ
- **菴懈・譌･**: 2026-03-29
- **蜆ｪ蜈亥ｺｦ**: 荳ｭ
- **隍・尅蠎ｦ**: 荳ｭ
- **迥ｶ諷・*: Completed

## 閭梧勹

`invoke` 縺ｮ task 螳溯｡後Ο繧ｰ縺ｯ `TaskLog` 縺ｨ縺励※ `task_logs` 繝・・繝悶Ν縺ｫ菫晏ｭ倥＆繧後ｋ縲・迴ｾ迥ｶ縺ｯ菫晏ｭ倅ｸ企剞繧・retention 縺ｮ莉慕ｵ・∩縺後↑縺上∝商縺・Ο繧ｰ縺ｯ闢・ｩ阪＠邯壹￠繧九・
莉雁屓縺ｮ逶ｸ隲・〒縺ｯ縲∽ｸ崎ｦ√↓縺ｪ縺｣縺溷商縺・task 繝ｭ繧ｰ繧貞ｮ壽悄蜑企勁縺励◆縺・・隕∽ｻｶ縺ｮ縺溘◆縺榊床縺ｯ谺｡縺ｮ騾壹ｊ縲・
- `created_at` 縺・1 繧ｫ譛亥燕繧医ｊ蜿､縺・`TaskLog` 繧貞炎髯､縺吶ｋ
- 蜑企勁蜃ｦ逅・・ task 縺ｨ縺励※螳溯｣・☆繧・- `arq` 縺ｮ cron 縺ｧ豈取律 9:00 縺ｫ閾ｪ蜍募ｮ溯｡後☆繧・
縺吶ｊ蜷医ｏ縺帷ｵ先棡:

- 縲・ 繧ｫ譛亥燕縲阪・ 30 譌･縺ｧ謇ｱ縺・- 蟆・擂 15 譌･縺ｪ縺ｩ縺ｸ螟峨∴繧・☆縺・ｈ縺・∽ｿ晄戟譌･謨ｰ縺ｯ險ｭ螳壹＠繧・☆縺・ｽ｢縺ｫ縺吶ｋ
- 譌｢螳壹〒縺ｯ `is_running=True` 縺ｯ蜑企勁蟇ｾ雎｡螟悶↓縺吶ｋ
- 縺溘□縺怜・菴灘炎髯､繧呈怏蜉ｹ縺ｫ縺吶ｋ繝輔Λ繧ｰ繧呈戟縺ｦ繧九ｈ縺・↓縺吶ｋ
- 菫晄戟譌･謨ｰ縺ｮ譌｢螳壼､縺ｯ `config` 縺ｫ謖√■縲》ask 蠑墓焚縺ｧ override 縺ｧ縺阪ｋ繧医≧縺ｫ縺吶ｋ
- 蜈ｨ菴灘炎髯､繝輔Λ繧ｰ縺ｯ CLI 縺九ｉ縺ｮ謇句虚謫堺ｽ懊↓髯仙ｮ壹☆繧・- 菫晄戟譌･謨ｰ縺ｮ譌｢螳壼､縺ｯ `src/fast_domain/invoke/config.py` 縺ｮ `TaskConfig` 縺ｫ鄂ｮ縺・- retention task 閾ｪ霄ｫ縺ｮ驕主悉繝ｭ繧ｰ繧ょ炎髯､蟇ｾ雎｡縺ｫ蜷ｫ繧√※繧医＞
- timezone 隲也せ縺ｯ縺薙・ issue 縺ｧ縺ｯ謇ｱ繧上★縲∝ｿ・ｦ√↑繧・Arq 蛛ｴ縺ｮ蛻･隲也せ縺ｨ縺吶ｋ

## 迴ｾ迥ｶ隱ｿ譟ｻ

### 1. TaskLog 蝓ｺ逶､縺ｯ縺吶〒縺ｫ縺ゅｋ

- `TaskLog` 繝｢繝・Ν縺ｯ `created_at` 繧呈戟縺｡縲√ユ繝ｼ繝悶Ν蜷阪・ `task_logs`
- `TaskLogManager` 縺ｯ create / update / finalize / running 蛻､螳壹∪縺ｧ謠蝉ｾ帙＠縺ｦ縺・ｋ
- `TaskLogRepository` 縺ｯ create / latest 蜿門ｾ・/ list filter 縺ｯ縺ゅｋ縺後〉etention 蜷代￠縺ｮ蜑企勁 API 縺ｯ縺ｾ縺縺ｪ縺・
遒ｺ隱阪ヵ繧｡繧､繝ｫ:

- `src/fast_domain/invoke/models.py`
- `src/fast_domain/invoke/manager.py`
- `src/fast_domain/invoke/repository.py`

### 2. invoke task 繧・Arq cron 縺ｫ霈峨○繧倶ｻ慕ｵ・∩縺ｯ縺吶〒縺ｫ縺ゅｋ

- `@task(..., arq_cron={...})` 縺ｧ cron metadata 繧・task object 縺ｫ莉倅ｸ弱〒縺阪ｋ
- `register_invoke_task_crons(...)` 縺・task package 縺九ｉ `arq_cron` 莉倥″ task 繧呈鏡縺・『orker registry 縺ｫ cron 逋ｻ骭ｲ縺吶ｋ
- `fast_domain.tasks.arq_defs` 縺ｯ `fast_domain.tasks` 驟堺ｸ九・ task 繧・cron bridge 蟇ｾ雎｡縺ｨ縺励※隱ｭ縺ｿ霎ｼ繧

遒ｺ隱阪ヵ繧｡繧､繝ｫ:

- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/tasks/arq_defs.py`

### 3. worker 蛛ｴ縺ｮ cron 譛牙柑蛹悶・譌｢蟄俶婿驥昴↓荵励ｌ繧・
- worker 縺ｯ `fast_domain_config.get_arq_definition_packages()` 縺九ｉ `*.arq_defs` 繧帝寔邏・☆繧・- `config.arq.cron_enabled = True` 縺ｮ縺ｨ縺阪□縺・cron job 縺・worker 縺ｫ霈峨ｋ
- `tasks.worker-start` 縺ｯ `FAST_DOMAIN_ARQ_CRON_ENABLED=1` 繧剃ｻ倥￠縺ｦ Arq worker 繧定ｵｷ蜍輔☆繧・
遒ｺ隱阪ヵ繧｡繧､繝ｫ:

- `src/fast_domain/config.py`
- `src/fast_domain/arq/worker_builder.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/config_hook.py`

### 4. 譌｢蟄伜ｮ溯｣・・霑代＞蜑堺ｾ・
- assets 縺ｧ縺ｯ `@task(track=True, arq_cron={...})` 縺ｧ螳壽悄螳溯｡・task 繧貞ｮ夂ｾｩ貂医∩
- invoke-arq bridge 縺ｮ unit / integration test 繧ょｭ伜惠縺吶ｋ

遒ｺ隱阪ヵ繧｡繧､繝ｫ:

- `src/fast_domain/assets/tasks/assets.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`

## 蝠城｡瑚ｪｬ譏・
`TaskLog` 縺ｯ驕狗畑荳翫・隕ｳ貂ｬ縺ｫ縺ｯ譛臥畑縺縺後∝商縺・Ο繧ｰ繧堤┌蛻ｶ髯舌↓菫晄戟縺吶ｋ蠢・ｦ√・阮・＞縲・縺薙・縺ｾ縺ｾ縺ｧ縺ｯ `task_logs` 縺悟｢励∴邯壹￠縲．B 螳ｹ驥上→蜿ら・繝弱う繧ｺ縺悟｢励∴繧九・
荳譁ｹ縺ｧ縲∵里蟄倩ｨｭ險医↓縺ｯ谺｡縺ｮ蜑肴署縺後≠繧九・
- task 縺ｮ閾ｪ蜍慕匱隕九・ feature declaration 縺ｨ `config.get_task_packages()` 繝吶・繧ｹ
- cron 逋ｻ骭ｲ縺ｯ `arq_defs` 縺ｨ invoke-arq bridge 繧剃ｽｿ縺・- `TaskLog` 縺ｮ running 迥ｶ諷九・ duplicate check 繧・API 縺ｮ陦ｨ遉ｺ縺ｫ繧ょ茜逕ｨ縺輔ｌ繧・
縺昴・縺溘ａ縲∝腰邏斐↑ SQL 霑ｽ蜉縺ｧ縺ｯ縺ｪ縺上∵里蟄倥・ task / arq 縺ｮ extension point 縺ｫ豐ｿ縺｣縺ｦ螳溯｣・☆繧句ｿ・ｦ√′縺ゅｋ縲・
## 隨ｬ荳譯・
### 螳溯｣・婿驥・
1. `fast_domain.tasks` 驟堺ｸ九↓ TaskLog retention 逕ｨ task 繧定ｿｽ蜉縺吶ｋ
2. task 譛ｬ菴薙〒縺ｯ `created_at` 縺・cutoff 繧医ｊ蜿､縺・`TaskLog` 繧貞炎髯､縺吶ｋ
3. task 縺ｫ縺ｯ `@task(track=True, arq_cron={"hour": 9, "minute": 0})` 繧剃ｻ倥￠繧・4. 譌｢蟄倥・ `fast_domain.tasks.arq_defs` 縺九ｉ cron bridge 縺ｫ諡ｾ繧上○繧・5. 蜑企勁莉ｶ謨ｰ繝ｻcutoff繝ｻ髯､螟匁擅莉ｶ繧定ｿ斐＠縲ゝaskLog 縺ｫ邨先棡繧呈ｮ九☆

### 諠ｳ螳夐・鄂ｮ

- `src/fast_domain/tasks/...`
- 譌｢蟄倥・ `src/fast_domain/tasks/arq_defs.py` 縺ｯ螟画峩譛蟆上√∪縺溘・螟画峩荳崎ｦ√・諠ｳ螳・
### 諠ｳ螳壹☆繧句炎髯､譚｡莉ｶ縺ｮ蛻晄悄譯・
- 蝓ｺ譛ｬ譚｡莉ｶ: `created_at < cutoff`
- cutoff 蛻晄悄譯・ `now - timedelta(days=30)`
- 蛻晄悄譯医〒縺ｯ `is_running=True` 縺ｮ陦後・髯､螟悶☆繧・- 菫晄戟譌･謨ｰ縺ｮ譌｢螳壼､縺ｯ `config` 縺ｫ謖√■縲》ask 蠑墓焚縺ｧ蟾ｮ縺玲崛縺医ｉ繧後ｋ繧医≧縺ｫ縺吶ｋ
- 譌｢螳壼､縺ｮ鄂ｮ縺榊ｴ謇縺ｯ `TaskConfig` 縺ｨ縺吶ｋ
- `is_running=True` 繧貞性繧√◆蜈ｨ菴灘炎髯､縺ｯ CLI 縺九ｉ縺ｮ譏守､ｺ繝輔Λ繧ｰ譎ゅ・縺ｿ蜿ｯ閭ｽ縺ｫ縺吶ｋ

`is_running=True` 縺ｮ髯､螟悶・縲∝ｮ牙・蛛ｴ縺ｮ蛻晄悄譁ｹ驥昴・stale 縺ｪ running 繝輔Λ繧ｰ縺ｮ閾ｪ蜍穂ｿｮ豁｣縺ｯ `TaskLogManager.get_running_task_names()` 縺ｫ蟄伜惠縺吶ｋ縺後〉etention task 蛛ｴ縺ｧ蜿､縺・running 陦後∪縺ｧ豸医☆縺ｨ duplicate check 縺ｮ蜑肴署縺ｫ蠖ｱ髻ｿ縺吶ｋ蜿ｯ閭ｽ諤ｧ縺後≠繧九・
## 隕∫｢ｺ隱崎ｫ也せ

### 1. 縲・繧ｫ譛亥燕縲阪・螳夂ｾｩ

- 豎ｺ螳・ 30 譌･邨碁℃縺ｧ蜑企勁
- 陬懆ｶｳ: 蟆・擂 15 譌･縺ｪ縺ｩ縺ｸ螟画峩縺励ｄ縺吶＞繧医≧縲∽ｿ晄戟譌･謨ｰ縺ｮ譌｢螳壼､縺ｯ `TaskConfig` 縺ｫ謖√▽
- 陬懆ｶｳ: 荳譎ら噪縺ｪ螟画峩縺ｯ task 蠑墓焚縺ｧ override 縺ｧ縺阪ｋ繧医≧縺ｫ縺吶ｋ

### 2. `is_running=True` 縺ｮ蜿､縺・Ξ繧ｳ繝ｼ繝峨ｒ縺ｩ縺・桶縺・°

- 豎ｺ螳・ 譌｢螳壹〒縺ｯ螳牙・縺ｮ縺溘ａ蜑企勁蟇ｾ雎｡螟悶↓縺吶ｋ
- 霑ｽ蜉隕∽ｻｶ: 譏守､ｺ繝輔Λ繧ｰ縺ｧ `is_running=True` 繧貞性繧√◆蜈ｨ菴灘炎髯､繧ょ庄閭ｽ縺ｫ縺吶ｋ
- 蛻ｶ邏・ 蜈ｨ菴灘炎髯､繝輔Λ繧ｰ縺ｯ CLI 謫堺ｽ懊↓髯仙ｮ壹＠縲∝ｮ壽悄 cron 螳溯｡後〒縺ｯ菴ｿ繧上↑縺・
### 3. task 閾ｪ霄ｫ縺ｮ繝ｭ繧ｰ菫晄戟縺ｨ縺ｮ髢｢菫・
- 豎ｺ螳・ retention task 閾ｪ霄ｫ縺ｮ驕主悉繝ｭ繧ｰ繧ょ炎髯､蟇ｾ雎｡縺ｧ繧医＞

### 4. 9:00 縺ｮ繧ｿ繧､繝繧ｾ繝ｼ繝ｳ

- 縺薙・ issue 縺ｧ縺ｯ繧ｹ繧ｳ繝ｼ繝怜､・- 蠢・ｦ√↑繧・Arq 蛛ｴ縺ｮ timezone 蟇ｾ蠢懊→縺励※蛻･隲也せ縺ｧ謇ｱ縺・
## 螳溯｣・ｨ育判

1. retention task 縺ｮ雋ｬ蜍吶ｒ遒ｺ螳壹☆繧・2. `TaskConfig` 縺ｫ retention 譌･謨ｰ縺ｮ譌｢螳壼､繧呈戟縺､鬆・岼繧定ｿｽ蜉縺吶ｋ
3. task 蠑墓焚縺ｧ retention 譌･謨ｰ繧・override 縺ｧ縺阪ｋ繧医≧縺ｫ縺吶ｋ
4. `TaskLog` 蜑企勁蜃ｦ逅・ｒ repository 縺ｾ縺溘・ task 蜀・helper 縺ｫ霑ｽ蜉縺吶ｋ
5. `@task(track=True, arq_cron={"hour": 9, "minute": 0})` 縺ｮ task 繧・`fast_domain.tasks` 驟堺ｸ九↓螳溯｣・☆繧・6. `is_running=True` 繧帝勁螟悶☆繧区里螳壼虚菴懊→縲，LI 髯仙ｮ壹・蜈ｨ菴灘炎髯､繝輔Λ繧ｰ繧呈紛逅・☆繧・7. task 螳溯｡檎ｵ先棡縺ｮ霑泌唆蠖｢蠑上ｒ豎ｺ繧√ｋ
8. unit test 繧定ｿｽ蜉縺吶ｋ
9. integration test 縺ｧ invoke-arq cron bridge 邨檎罰縺ｮ逋ｻ骭ｲ縺ｨ螳溯｡後ｒ遒ｺ隱阪☆繧・10. guide 縺ｾ縺溘・驕狗畑繝峨く繝･繝｡繝ｳ繝医↓ retention task 縺ｮ謇ｱ縺・ｒ霑ｽ險倥☆繧・
## 繝・せ繝郁ｨ育判

### Unit Test

- retention 譚｡莉ｶ縺ｫ蜷医≧蜿､縺・Ο繧ｰ縺縺代′蜑企勁縺輔ｌ繧・- cutoff 蠅・阜縺ｮ繝ｭ繧ｰ縺梧悄蠕・←縺翫ｊ谿九ｋ/豸医∴繧・- `is_running=True` 縺ｮ繝ｭ繧ｰ縺梧里螳壹〒髯､螟悶＆繧後ｋ縺薙→繧堤｢ｺ隱阪☆繧・- 蜈ｨ菴灘炎髯､繝輔Λ繧ｰ譛牙柑譎ゅ・ `is_running=True` 繧ょ炎髯､蟇ｾ雎｡縺ｫ縺ｪ繧九％縺ｨ繧堤｢ｺ隱阪☆繧・- `TaskConfig` 縺ｮ菫晄戟譌･謨ｰ譌｢螳壼､縺・task 螳溯｡後↓蜿肴丐縺輔ｌ繧九％縺ｨ繧堤｢ｺ隱阪☆繧・- task 蠑墓焚 override 縺・`TaskConfig` 譌｢螳壼､繧医ｊ蜆ｪ蜈医＆繧後ｋ縺薙→繧堤｢ｺ隱阪☆繧・- 蜈ｨ菴灘炎髯､繝輔Λ繧ｰ縺・CLI 逕ｨ縺ｮ蠑墓焚縺ｨ縺励※縺ｮ縺ｿ菴ｿ繧上ｌ繧九％縺ｨ繧堤｢ｺ隱阪☆繧・- task 縺ｮ霑泌唆邨先棡縺ｫ蜑企勁莉ｶ謨ｰ縺ｨ cutoff 縺悟性縺ｾ繧後ｋ縺薙→繧堤｢ｺ隱阪☆繧・
### Integration Test

- `@task(..., arq_cron=...)` 縺ｮ metadata 縺・bridge 縺ｧ cron 逋ｻ骭ｲ縺輔ｌ繧・- cron wrapper 螳溯｡後〒 retention task 縺瑚ｵｷ蜍輔＠縲ゝaskLog 縺ｫ邨先棡縺梧ｮ九ｋ
- 螳・DB 荳翫〒蜿､縺・`TaskLog` 縺悟炎髯､縺輔ｌ繧・
## 螳御ｺ・渕貅・
- retention 逕ｨ invoke task 縺瑚ｿｽ蜉縺輔ｌ縺ｦ縺・ｋ
- 豈取律 9:00 縺ｮ Arq cron 縺ｫ荵励ｋ
- 1 繧ｫ譛郁ｶ・・ `TaskLog` 繧貞炎髯､縺ｧ縺阪ｋ
- 菫晄戟譌･謨ｰ繧貞､峨∴繧・☆縺・ｽ｢縺ｧ謖・ｮ壹〒縺阪ｋ
- 菫晄戟譌･謨ｰ縺ｮ譌｢螳壼､縺・`TaskConfig` 縺ｧ邂｡逅・＆繧後ｋ
- task 蠑墓焚縺ｧ菫晄戟譌･謨ｰ繧・override 縺ｧ縺阪ｋ
- `is_running=True` 髯､螟悶′譌｢螳壹↓縺ｪ縺｣縺ｦ縺・ｋ
- 蠢・ｦ∵凾縺ｮ縺ｿ CLI 謫堺ｽ懊〒蜈ｨ菴灘炎髯､繝輔Λ繧ｰ繧呈欠螳壹＠縺ｦ蜍穂ｽ懊ｒ蛻・ｊ譖ｿ縺医ｉ繧後ｋ
- 蜑企勁譚｡莉ｶ縺ｮ險ｭ險亥愛譁ｭ縺後ラ繧ｭ繝･繝｡繝ｳ繝亥喧縺輔ｌ縺ｦ縺・ｋ
- unit / integration test 縺瑚ｿｽ蜉縺輔ｌ縺ｦ縺・ｋ

## 縺吶ｊ蜷医ｏ縺帙＠縺溘＞轤ｹ

- retention task 縺ｮ task 蜷阪→驟咲ｽｮ蝣ｴ謇繧・`fast_domain.tasks` 讓呎ｺ悶〒繧医＞縺・- `TaskConfig` 縺ｮ鬆・岼蜷阪ｒ `task_log_retention_days` 縺ｫ縺吶ｋ縺句挨蜷阪↓縺吶ｋ縺・- CLI 髯仙ｮ壹ヵ繝ｩ繧ｰ縺ｮ蜷榊燕繧・`include_running` 縺ｫ縺吶ｋ縺句挨蜷阪↓縺吶ｋ縺・
## 髢｢騾｣繝峨く繝･繝｡繝ｳ繝・
- `docs/guides/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/invoke/README.md`
- `docs/guides/invoke/tracked_task.md`
- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/feature/feature_declaration_guide.md`

## 髢｢騾｣ Issue

- `docs/issues/completed/028_invoke_arq_integration.md`
- `docs/issues/completed/029_create_invoke_task_for_arq_bridge.md`
- `docs/issues/completed/049_arq_worker_registry_for_feature_composition.md`

