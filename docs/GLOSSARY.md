# Terminology glossary

Wealth Tracker separates **financial allocation** from **app login access**. Use these terms
consistently in UI copy and documentation.

| Term | Meaning | Where it appears | API / DB identifier (unchanged) |
|---|---|---|---|
| **Household** | The shared ledger / workspace whose assets, loans, insurance policies, businesses, income and reports are tracked together. | Registration, Settings → Household details, topbar filter option meaning “all family members + unassigned”. | `household_id` |
| **Household-wide** | Data or pages that ignore the topbar family-member filter and always show the full household. | History, Settings, Dashboard activity feed, scope banner. | - |
| **Family member** *(allocation owner)* | A person (or **“Joint”**) to whom assets, loans, policies, business capital or monthly income can be allocated. **Does not need a login account.** | Settings → Family members, topbar filter, asset/loan/insurance/business forms, ownership splits. | `owner`, `owner_allocations` |
| **Custom view** | A saved group of family members for combined net worth, assets, loans and insurance. | Settings → Custom views, topbar filter. | `view_id` |
| **Login account** | A person who can sign in to the app and share the household ledger. | Settings → Members & access, invites, sessions. | `users` |
| **Access role** | Sign-in permission level for a login account. | Settings → Members & access, Settings → Household details, invite form. | `role` (`"owner"` \| `"member"`) |
| **Household admin** | Access role with full ledger access plus settings, invites, access management, backups, metal rates, family members, custom views and REST agent tokens. | Role badge, invite dropdown, permission notices. | `role = "owner"` |
| **Standard member** | Access role with shared access to the household ledger, without household administration controls. | Role badge, invite dropdown. | `role = "member"` |

## Guidelines

- Reserve **Household admin** / **Standard member** for login permissions; do not use bare
  **Owner** or **Member** to refer to both login accounts and allocation owners.
- Use **Family member** (or **Ownership** for split percentages) when labeling who holds an
  asset, loan, insurance policy, business capital entry or income record.
- API field names (`owner`, `owner_allocations`), enum values (`"owner"`, `"member"`), route
  paths and DOM IDs remain unchanged for backwards compatibility.
