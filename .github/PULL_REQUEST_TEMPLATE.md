## 做了什么

## 为什么

## 验证

- [ ] `python3 -m unittest discover -s tests` 全绿
- [ ] `python3 tools/eval.py` 全过（如涉及行为变化，已新增/修改用例）
- [ ] `python3 tools/release_check.py . --deny-file <仓库外词表>` FAIL 0
- [ ] 没有引入第三方依赖；`core/` 仍无网络/子进程
- [ ] 中英文 README 已同步（如涉及文档）
