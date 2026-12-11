## MANDATORY INSTRUCTIONS FOR CLAUDE

Before starting any phase:
1. Read PHASE_COMMANDS.md.
2. Read HANDOVER.md.
3. Read CURRENT_STATUS.md or PROJECT_STATUS.md.
4. Inspect the existing code before making changes.

After completing any phase:
1. Update PHASE_COMMANDS.md.
2. Update project status and handover documentation.
3. Update CHANGELOG.md.
4. Document commands, tests and verification results.
5. Never mark a phase complete without successful verification.
# TrustDrive – Phase Commands & Development Workflow

## 1. Git Workflow

### Check current branch
```powershell
git branch
```

### Check working tree
```powershell
git status
```

### Pull latest changes
```powershell
git pull origin main
```

### Create a new phase branch
```powershell
git checkout -b phase-name
```

### Switch branches
```powershell
git checkout branch-name
```

### Stage and commit changes
```powershell
git add .
git commit -m "Description of changes"
```

### Push current branch
```powershell
git push -u origin phase-name
```

## 2. Project Environment

### Activate virtual environment
```powershell
.venv\Scripts\Activate.ps1
```

### Install dependencies
```powershell
pip install -r requirements.txt
```

### Run tests
```powershell
pytest -v
```

## 3. Phase-wise Development

| Phase | Objective | Status |
|---|---|---|
| Phase 1 | Project foundation and architecture | Completed |
| Phase 2 | Simulation foundation | Completed |
| Phase 3 | Baseline LKA controller | Completed |
| Phase 4 | Candidate controller and comparison | Completed |
| Phase 5 | Scenario generation | Completed |
| Phase 6 | Sensor fault injection | Completed |
| Phase 7 | Risk engine | Completed |
| Phase 8 | Safety Oracle | Completed |
| Phase 9 | Baseline vs Candidate Comparison | Completed |
| Phase 10 | Release gates & suite recommendation | Implemented locally (pending commit) |
| Phase 11 | Streamlit dashboard and integration | Pending |
| Phase 12 | Final validation, documentation & demo | Pending |

*Update this table whenever a phase is completed or the scope changes.*

## 4. Phase Completion Checklist

- [ ] Implementation completed.
- [ ] Unit tests passed.
- [ ] Integration tests passed.
- [ ] Existing functionality verified.
- [ ] Documentation updated.
- [ ] CHANGELOG updated.
- [ ] HANDOVER.md updated.
- [ ] CURRENT_STATUS.md updated.
- [ ] Local execution verified.
- [ ] Backup ZIP created.
- [ ] Changes committed and pushed.

## 5. Claude Account Handover

Before switching accounts or reaching usage limits:

1. Save all modified source files.
2. Update HANDOVER.md.
3. Update CURRENT_STATUS.md.
4. Update CHANGELOG.md.
5. Export/download the complete project.
6. Verify that the downloaded files are present.
7. Commit and push completed work to GitHub.

## 6. Important Rules

- Never directly develop new phases on the main branch.
- Never overwrite the original Phase 1 backup.
- Keep phase-specific branches separate.
- Never consider a phase complete merely because the code was generated.
- Run tests and verify locally before merging.
- Keep the project software-only; hardware is future scope.