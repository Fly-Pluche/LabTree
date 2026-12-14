## Summary
Briefly describe the motivation and changes in this PR.

## Checklist
- [ ] Zero external runtime dependencies added (Python stdlib + vanilla JS/CSS/HTML only)
- [ ] Backward compatible with existing `.experiments/state.json` boards
- [ ] `python3 -m unittest discover -s tests -p "test_*.py" -v` passes
- [ ] `node --check labtree/web/app.js` passes
- [ ] `labtree doctor` passes on all `examples/`
- [ ] No private hostnames, secrets, or local user paths committed
