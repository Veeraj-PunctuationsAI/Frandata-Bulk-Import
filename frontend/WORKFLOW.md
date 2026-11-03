# Import Workflow - Clear User Journey

## 📊 Fixed Workflow (No More Confusion!)

### Step 1: Dashboard (Upload)
**Page:** `/` (Dashboard)

**What happens:**
1. User selects import type from dropdown
   - Unit Address Lists
   - Headquarters Addresses  
   - Partial/Contact Updates
2. User drags & drops file (or clicks to browse)
3. File validation runs:
   - Check file extension (.csv, .xlsx, .xls)
   - Check required columns
   - Check row count limit
4. If valid → Upload starts with progress bar
5. When upload reaches 100% → **Auto-navigate to Import Processing page**

---

### Step 2: Import Processing (Background Work)
**Page:** `/import-processing/:batchId` (e.g., `/import-processing/BATCH-2026-03-20`)

**What happens:**
1. **Processing phase** (shows animated loader):
   - Uploading file...
   - Validating data format...
   - Running exact match analysis...
   - Applying normalization rules...
   - Performing fuzzy matching...
   - Running AI analysis...
   - Generating summary...

2. **Results phase** (after processing complete):
   - Shows **Pre-processing Grouping Summary** modal/cards
   - Match type distribution:
     - ✅ Exact Match (4,102 records) - 76%
     - ✅ Normalized Match (485 records) - 9%
     - ⚠️ Fuzzy Match (523 records) - 10%
     - 🤖 AI Resolved (189 records) - 3%
     - 🔴 Need Review (87 records) - 2%
     - 📄 New Records (34 records) - 1%
   - Auto-approved count
   - Requires review count
   - New entries count
   - **Big button:** "Go to Review Queue" →

---

### Step 3: Review Queue (Manual Review)
**Page:** `/review-queue`

**What happens:**
1. User sees filtered list of records needing review
2. Can filter by match type
3. Uses keyboard shortcuts for speed:
   - [A] = Approve
   - [R] = Reject
   - [E] = Edit mode
   - Auto-advance to next record
4. Reviews all pending records
5. When done → Click "Apply All Changes to Database"

---

### Step 4: Change Logs (Audit Trail)
**Page:** `/change-logs`

**What happens:**
1. View all decisions made
2. Filter by action, user, batch
3. See before/after values
4. Export audit reports

---

## 🗺️ Navigation Structure

```
Left Sidebar:
├── Dashboard (Upload files here)
├── Review Queue (Review pending records)
├── Audit & Reporting (Charts & analytics)
├── Change Logs (Audit trail)
└── Settings (Admin configuration)

Note: "New Import" removed - upload happens on Dashboard!
```

---

## ✅ Why This Is Better

### Before (Confusing):
- Dashboard has upload
- "New Import" also has upload modal → **Duplicate!**
- User confused: "Where do I upload?"

### After (Clear):
- ✅ Dashboard = **Upload only**
- ✅ Upload → Auto-navigate to **Import Processing**
- ✅ Import Processing = **See results & summary**
- ✅ Import Processing → Button to **Review Queue**
- ✅ Review Queue = **Manual review work**
- ✅ Change Logs = **Audit trail**

---

## 📍 URL Structure

```
/                                    → Dashboard (Upload)
/import-processing/BATCH-2026-03-20  → Processing & Results
/review-queue                        → Manual Review
/audit-reporting                     → Charts & Analytics
/change-logs                         → Audit Trail
/settings                            → Configuration
```

---

## 🎯 User Stories

### Story 1: Admin uploads file
1. Goes to Dashboard
2. Selects "Unit Address Lists" from dropdown
3. Drags file → Upload starts
4. System navigates to `/import-processing/BATCH-xxx`
5. Sees processing stages (AI analysis, etc.)
6. Sees summary: 87 records need review
7. Clicks "Go to Review Queue"
8. Reviews 87 records using keyboard shortcuts
9. Clicks "Apply All Changes"
10. Done!

### Story 2: Uploader checks upload status
1. Goes to Dashboard
2. Sees upload history table
3. Clicks "View Details" on a batch
4. Navigates to `/import-processing/BATCH-xxx`
5. Sees the summary (can't review - no permission)

### Story 3: Reviewer reviews pending records
1. Goes to Review Queue directly
2. Filters by "Need Review" match type
3. Uses [A] [R] [E] keys to rapidly review
4. Completes 87 records in 10 minutes
5. Clicks "Apply All Changes"
6. Checks Change Logs to verify

---

## 🔔 Future Enhancements

1. **Real-time notifications:**
   - "Your import is processing..." (Dashboard)
   - "Processing complete - 87 records need review" (Notification bell)
   - Click notification → Go to Review Queue

2. **Background processing:**
   - User can close browser during processing
   - Email notification when complete
   - Re-open app → See completed import in history

3. **Batch actions:**
   - Select multiple records in Review Queue
   - Bulk approve/reject similar records
   - "Apply same decision to 5 similar records"

4. **Smart grouping:**
   - Group similar records together
   - "These 10 records have the same issue"
   - Review one → Apply to all
