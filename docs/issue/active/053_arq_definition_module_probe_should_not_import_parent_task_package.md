# Issue: `arq_defs.py` 荳榊惠遒ｺ隱阪・縺溘ａ縺ｫ隕ｪ task package 繧・import 縺励↑縺・
## 繧ｹ繝・・繧ｿ繧ｹ
- **菴懈・譌･**: 2026-03-29
- **蜆ｪ蜈亥ｺｦ**: 荳ｭ
- **隍・尅蠎ｦ**: 荳ｭ

## 蝠城｡瑚ｪｬ譏・
迴ｾ陦後・ Arq worker build 縺ｯ `importlib.import_module("<task_package>.arq_defs")` 縺ｧ
definition module 繧呈爾邏｢縺吶ｋ縲・
縺薙・譁ｹ蠑上〒縺ｯ縲∝ｯｾ雎｡ package 縺ｫ `arq_defs.py` 縺悟ｭ伜惠縺励↑縺・ｴ蜷医〒繧・Python import 縺ｮ驛ｽ蜷医〒隕ｪ package (`<task_package>`) 縺ｮ `__init__.py` 縺悟ｮ溯｡後＆繧後ｋ縲・縺昴・邨先棡縲》ask package 蛛ｴ縺・top-level import 繧貞､壹￥謖√▽縺ｨ縲・縲窟rq 螳夂ｾｩ縺檎┌縺・package 繧定ｪｿ縺ｹ縺溘□縺代阪〒 repository / model / 螟夜Κ萓晏ｭ倥・ import 蜑ｯ菴懃畑縺檎匱逕溘☆繧九・
莉雁屓縺ｮ `mine-py` 莠倶ｾ九〒縺ｯ preload 荳崎ｶｳ縺檎峩謗･蜴溷屏縺縺｣縺溘′縲・讒矩荳翫・ `arq_defs` probe 縺・parent package import 繧剃ｼｴ縺・せ閾ｪ菴薙′閼・＞縲・
## 譛溷ｾ・＆繧後ｋ蜍穂ｽ・
- `arq_defs.py` 縺ｮ譛臥┌遒ｺ隱阪〒隕ｪ task package 縺ｮ top-level 螳溯｡後ｒ縺ｪ繧九∋縺城∩縺代ｋ
- Arq definition 謗｢邏｢縺ｮ蜑ｯ菴懃畑繧呈怙蟆丞喧縺吶ｋ
- `arq_defs` 縺悟ｭ伜惠縺励↑縺・package 縺ｯ髱吶°縺ｫ skip 縺ｧ縺阪ｋ

## 螳溯｣・ｨ育判

1. 迴ｾ陦後・ import 繝吶・繧ｹ probe 縺碁∩縺代ｉ繧後ｋ縺九ｒ險ｭ險郁ｪｿ譟ｻ縺吶ｋ
2. `importlib.util.find_spec()` 縺ｪ縺ｩ繧剃ｽｿ縺｣縺溷憶菴懃畑縺ｮ蟆代↑縺・爾邏｢譁ｹ蠑上ｒ豈碑ｼ・☆繧・3. namespace package / 騾壼ｸｸ package / zip import 縺ｮ莠呈鋤諤ｧ繧呈紛逅・☆繧・4. 螳溯｣・庄蜷ｦ縺瑚ｦ九∴縺溘ｉ蛻･騾碑ｨｭ險亥愛譁ｭ縺ｨ test 譁ｹ驥昴ｒ蝗ｺ繧√ｋ

## 螳御ｺ・渕貅・
- 隕ｪ package import 繧帝∩縺代ｋ謗｢邏｢譁ｹ蠑上・蜿ｯ蜷ｦ縺梧紛逅・＆繧後※縺・ｋ
- 謗｡逕ｨ譁ｹ蠑上・莠呈鋤諤ｧ縺ｨ蛻ｶ邏・′譏取枚蛹悶＆繧後※縺・ｋ
- 螳溯｣・☆繧九↑繧牙屓蟶ｰ test 繧貞性繧螟画峩險育判縺御ｽ懊ｉ繧後※縺・ｋ

## 髢｢騾｣繝峨く繝･繝｡繝ｳ繝・
- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #052: ARQ worker build 蜑阪↓ model preload 繧定｡後≧](../completed/052_arq_worker_model_preload_for_task_package_imports.md)

