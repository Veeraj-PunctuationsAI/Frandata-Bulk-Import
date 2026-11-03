import { useState, useEffect } from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Label } from "../components/ui/label";
import { Slider } from "../components/ui/slider";
import { Switch } from "../components/ui/switch";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "../components/ui/table";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "../components/ui/dialog";
import {
  Settings2, Brain, Shield, Users, Loader2, CheckCircle2, Plus, Trash2,
} from "lucide-react";
import { settingsService } from "../services/settingsService";
import { userService } from "../services/userService";
import {  User, UserRole, SystemSetting } from "../types";
import { useAuthStore } from "../store/authStore";
import { toast } from "sonner";

export default function Settings() {
  const currentUser = useAuthStore((s) => s.user);

  // ── System Settings ──────────────────────────────────────────────────────
  const [systemSettings, setSystemSettings] = useState<SystemSetting[]>([]);
  const [loadingSettings, setLoadingSettings] = useState(true);
  const [fuzzyThreshold, setFuzzyThreshold] = useState([85]);
  const [savingFuzzy, setSavingFuzzy] = useState(false);
  const [companyThreshold, setCompanyThreshold] = useState([88]);
  const [savingCompany, setSavingCompany] = useState(false);
  const [contactThreshold, setContactThreshold] = useState([85]);
  const [savingContact, setSavingContact] = useState(false);
  const [updatingSettingKey, setUpdatingSettingKey] = useState<string | null>(null);


  // ── User Management ──────────────────────────────────────────────────────
  const [users, setUsers] = useState<User[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(true);
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [newUser, setNewUser] = useState({ Name: "", Email: "", Password: "", Role: "uploader" as UserRole });
  const [creatingUser, setCreatingUser] = useState(false);
  const [userError, setUserError] = useState("");

  useEffect(() => {
    userService.listUsers().then(setUsers).catch(() => {}).finally(() => setLoadingUsers(false));
  }, []);

  // Load system settings on mount
  useEffect(() => {
    setLoadingSettings(true);
    settingsService
      .getSettings()
      .then((s) => {
        setSystemSettings(s || []);
        const fuzzy = (s || []).find((x) => x.key === "fuzzy_match_threshold");
        if (fuzzy) {
          const n2 = Number(fuzzy.value);
          if (!Number.isNaN(n2)) setFuzzyThreshold([n2]);
        }
        const company = (s || []).find((x) => x.key === "fuzzy_company_threshold");
        if (company) {
          const n2 = Number(company.value);
          if (!Number.isNaN(n2)) setCompanyThreshold([n2]);
        }
        const contact = (s || []).find((x) => x.key === "fuzzy_contact_threshold");
        if (contact) {
          const n2 = Number(contact.value);
          if (!Number.isNaN(n2)) setContactThreshold([n2]);
        }
      })
      .catch(() => {})
      .finally(() => setLoadingSettings(false));
  }, []);

  // ── Handlers ──────────────────────────────────────────────────────────────

  const saveFuzzyThreshold = async () => {
    setSavingFuzzy(true);
    try {
      await settingsService.updateSetting("fuzzy_match_threshold", fuzzyThreshold[0]);
      toast.success("Address threshold saved");
    } catch {
      toast.error("Failed to save threshold");
    } finally {
      setSavingFuzzy(false);
    }
  };

  const saveCompanyThreshold = async () => {
    setSavingCompany(true);
    try {
      await settingsService.updateSetting("fuzzy_company_threshold", companyThreshold[0]);
      toast.success("Company threshold saved");
    } catch {
      toast.error("Failed to save threshold");
    } finally {
      setSavingCompany(false);
    }
  };

  const saveContactThreshold = async () => {
    setSavingContact(true);
    try {
      await settingsService.updateSetting("fuzzy_contact_threshold", contactThreshold[0]);
      toast.success("Contact threshold saved");
    } catch {
      toast.error("Failed to save threshold");
    } finally {
      setSavingContact(false);
    }
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setUserError("");
    setCreatingUser(true);
    try {
      const created = await userService.createUser(newUser);
      setUsers((prev) => [...prev, created]);
      setCreateDialogOpen(false);
      setNewUser({ Name: "", Email: "", Password: "", Role: "uploader" });
      toast.success("User created successfully");
    } catch (err: any) {
        const detail = err?.response?.data?.detail;
        const msg = typeof detail === "string" ? detail : detail?.message ?? (detail ? JSON.stringify(detail) : null);
        const errorMsg = msg || "Failed to create user.";
        setUserError(errorMsg);
        toast.error(errorMsg);
    } finally {
      setCreatingUser(false);
    }
  };

  const handleDeactivateUser = async (userId: string) => {
    if (userId === currentUser?.Id) { toast.error("You cannot deactivate your own account."); return; }
    try {
      await userService.deleteUser(userId);
      setUsers((prev) => prev.map((u) => u.Id === userId ? { ...u, IsActive: false } : u));
      toast.success("User deactivated");
    } catch {
      toast.error("Failed to deactivate user");
    }
  };

  const handleRoleChange = async (userId: string, role: UserRole) => {
    if (userId === currentUser?.Id) { toast.error("You cannot change your own role."); return; }
    try {
      await userService.updateUser(userId, { Role: role });
      setUsers((prev) => prev.map((u) => u.Id === userId ? { ...u, Role: role } : u));
      toast.success("Role updated");
    } catch {
      toast.error("Failed to update role");
    }
  };

  

  return (
    <div className="p-4 lg:p-8">
      <div className="w-full mx-auto">
        <div className="mb-6 lg:mb-8">
          <h1 className="text-2xl lg:text-3xl font-bold text-foreground mb-1">Settings</h1>
          <p className="text-sm text-muted-foreground">Configure system behavior, AI rules, and user access.</p>
        </div>

        <Tabs defaultValue="matching">
          <TabsList className="mb-6 flex-wrap h-auto gap-1">
            <TabsTrigger value="matching" className="gap-2"><Brain className="size-4" />Matching</TabsTrigger>
            <TabsTrigger value="users" className="gap-2"><Users className="size-4" />Users</TabsTrigger>
          </TabsList>

          {/* ── Matching ───────────────────────────────────────────────────── */}
          <TabsContent value="matching">
            {loadingSettings ? (
              <div className="flex items-center justify-center py-16">
                <Loader2 className="size-8 animate-spin text-muted-foreground" />
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* ── Fuzzy Thresholds ── */}
                <Card className="border-border">
                  <CardHeader>
                    <CardTitle>Fuzzy Match Thresholds</CardTitle>
                    <CardDescription>
                      Minimum score (0–100) required for a field to be considered a fuzzy match.
                      Higher values mean stricter matching.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-6">
                    {(
                      [
                        { label: "Address", value: fuzzyThreshold, set: setFuzzyThreshold, saving: savingFuzzy, save: saveFuzzyThreshold, color: "text-blue-600" },
                        { label: "Company / Franchisee", value: companyThreshold, set: setCompanyThreshold, saving: savingCompany, save: saveCompanyThreshold, color: "text-violet-600" },
                        { label: "Contact Name", value: contactThreshold, set: setContactThreshold, saving: savingContact, save: saveContactThreshold, color: "text-emerald-600" },
                      ] as const
                    ).map(({ label, value, set, saving, save, color }) => (
                      <div key={label} className="space-y-2">
                        <div className="flex items-center justify-between">
                          <Label className="text-sm font-medium">{label}</Label>
                          <div className="flex items-center gap-2">
                            <span className={`text-lg font-bold tabular-nums ${color}`}>{value[0]}</span>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={save}
                              disabled={saving}
                              className="h-7 px-3 text-xs gap-1"
                            >
                              {saving && <Loader2 className="size-3 animate-spin" />}
                              Save
                            </Button>
                          </div>
                        </div>
                        <Slider min={50} max={100} step={1} value={value} onValueChange={set} className="w-full" />
                        <div className="flex justify-between text-xs text-muted-foreground">
                          <span>50 — Permissive</span>
                          <span>100 — Exact only</span>
                        </div>
                      </div>
                    ))}
                  </CardContent>
                </Card>

                <Card className="border-border">
                  <CardHeader>
                    <CardTitle>Matching Options</CardTitle>
                    <CardDescription>Toggle processing features globally.</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className="space-y-4">
                      {[
                        { key: "ai_match_enabled", label: "AI Matching", desc: "AI-assisted record resolution" }
                      ].map((opt) => {
                        const setting = systemSettings.find((s) => s.key === opt.key);
                        const checked = setting?.value !== false && setting?.value !== "false" ? true : false;
                        const isUpdating = updatingSettingKey === opt.key;
                        return (
                          <div key={opt.key} className="flex items-center justify-between py-2 border-b border-border last:border-0">
                            <div>
                              <div className="text-sm font-medium text-foreground flex items-center gap-2">
                                <span>{opt.label}</span>
                                {isUpdating && <Loader2 className="size-3.5 animate-spin text-primary shrink-0" />}
                              </div>
                              <div className="text-xs text-muted-foreground">{opt.desc}</div>
                            </div>
                            <div className="flex items-center gap-2">
                              {isUpdating && <span className="text-xs text-muted-foreground font-medium animate-pulse">Saving...</span>}
                              <Switch
                                checked={checked}
                                disabled={isUpdating}
                                onCheckedChange={async (v) => {
                                  if (isUpdating) return;
                                  setUpdatingSettingKey(opt.key);
                                  try {
                                    await settingsService.updateSetting(opt.key, v);
                                    setSystemSettings((prev) => prev.map((p) => p.key === opt.key ? { ...p, value: v } : p));
                                    toast.success("Setting updated");
                                  } catch {
                                    toast.error("Failed to update setting");
                                  } finally {
                                    setUpdatingSettingKey(null);
                                  }
                                }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>

          {/* ── User Management ────────────────────────────────────────────── */}
          <TabsContent value="users">
            <Card className="border-border">
              <CardHeader>
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div>
                    <CardTitle>User Management</CardTitle>
                    <CardDescription>Manage team members and their roles.</CardDescription>
                  </div>
                  <Button onClick={() => setCreateDialogOpen(true)} className="gap-2">
                    <Plus className="size-4" /> Add User
                  </Button>
                </div>
              </CardHeader>
              <CardContent>
                <Table>
                  <TableHeader>
                    <TableRow className="bg-muted/50">
                      <TableHead>User</TableHead>
                      <TableHead>Role</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Actions</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {loadingUsers ? (
                      Array.from({ length: 4 }).map((_, i) => (
                        <TableRow key={i}>
                          {Array.from({ length: 4 }).map((_, j) => (
                            <TableCell key={j}><div className="h-4 bg-muted rounded animate-pulse" /></TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : users.length > 0 ? (
                      users.map((u) => {
                        const isSelf = u.Id === currentUser?.Id;
                        return (
                        <TableRow key={u.Id} className="hover:bg-muted/50">
                          <TableCell>
                            <div className="flex items-center gap-3">
                              <div className="size-8 rounded-full bg-blue-600 flex items-center justify-center text-white text-xs font-bold cursor-pointer">
                                {u.Name.charAt(0).toUpperCase()}
                              </div>
                              <div>
                                <div className="font-medium text-foreground text-sm">
                                  {u.Name}
                                  {isSelf && <span className="ml-2 text-xs text-muted-foreground font-normal">(you)</span>}
                                </div>
                                <div className="text-xs text-muted-foreground">{u.Email}</div>
                              </div>
                            </div>
                          </TableCell>
                          <TableCell>
                            <Select
                              value={u.Role}
                              onValueChange={(v) => handleRoleChange(u.Id, v as UserRole)}
                              disabled={isSelf}
                            >
                              <SelectTrigger className="w-32 h-8 text-xs" title={isSelf ? "You cannot change your own role" : undefined}>
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="uploader">Uploader</SelectItem>
                                <SelectItem value="reviewer">Reviewer</SelectItem>
                                <SelectItem value="admin">Admin</SelectItem>
                              </SelectContent>
                            </Select>
                          </TableCell>
                          <TableCell>
                            <Badge className={u.IsActive !== false
                              ? "bg-green-100 text-green-700 hover:bg-green-100"
                              : "bg-muted text-muted-foreground hover:bg-muted"}>
                              {u.IsActive !== false ? "Active" : "Inactive"}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-right">
                            {u.IsActive !== false && !isSelf && (
                              <Button
                                variant="ghost"
                                size="sm"
                                className="text-red-500 hover:text-red-700 hover:bg-red-50 gap-1"
                                onClick={() => handleDeactivateUser(u.Id)}
                              >
                                <Trash2 className="size-3" /> Deactivate
                              </Button>
                            )}
                          </TableCell>
                        </TableRow>
                        );
                      })
                    ) : (
                      <TableRow>
                        <TableCell colSpan={4} className="text-center text-muted-foreground py-8">
                          No users found.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>

      {/* Create User Dialog */}
      <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Add New User</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateUser}>
            <div className="space-y-3 py-2">
              {userError && (
                <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                  {userError}
                </div>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="newName">Full Name</Label>
                <Input id="newName" required value={newUser.Name} onChange={(e) => setNewUser({ ...newUser, Name: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="newEmail">Email</Label>
                <Input id="newEmail" type="email" required value={newUser.Email} onChange={(e) => setNewUser({ ...newUser, Email: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="newPassword">Temporary Password</Label>
                <Input id="newPassword" type="password" required value={newUser.Password} onChange={(e) => setNewUser({ ...newUser, Password: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label>Role</Label>
                <Select value={newUser.Role} onValueChange={(v) => setNewUser({ ...newUser, Role: v as UserRole })}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="uploader">Uploader</SelectItem>
                    <SelectItem value="reviewer">Reviewer</SelectItem>
                    <SelectItem value="admin">Admin</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setCreateDialogOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={creatingUser} className="gap-2">
                {creatingUser && <Loader2 className="size-4 animate-spin" />}
                Create User
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
