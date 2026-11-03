import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Badge } from "../components/ui/badge";
import { Separator } from "../components/ui/separator";
import { User, Shield, KeyRound, Loader2, CheckCircle2 } from "lucide-react";
import { useAuthStore } from "../store/authStore";
import { authService } from "../services/authService";
import { toast } from "sonner";

const roleMeta: Record<string, { label: string; color: string; description: string }> = {
  admin: {
    label: "Administrator",
    color: "bg-purple-100 text-purple-700",
    description: "Full system access — user management, settings, audit logs.",
  },
  reviewer: {
    label: "Reviewer",
    color: "bg-blue-100 text-blue-700",
    description: "Can review, edit, and approve/reject import records.",
  },
  uploader: {
    label: "Uploader",
    color: "bg-green-100 text-green-700",
    description: "Can upload files and view processing results.",
  },
};

export default function ProfilePage() {
  const user = useAuthStore((s) => s.user);
  const updateUser = useAuthStore((s) => s.updateUser);
  const role = roleMeta[user?.Role ?? "uploader"];

  const [saving, setSaving] = useState(false);
  const [name, setName] = useState(user?.Name ?? "");

  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [pwError, setPwError] = useState("");
  const [pwSaving, setPwSaving] = useState(false);

  const handleProfileSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const updated = await authService.updateProfile(name.trim());
      updateUser(updated);
      toast.success("Profile updated");
    } catch (err: any) {
      toast.error(err?.response?.data?.detail ?? "Failed to update profile");
    } finally {
      setSaving(false);
    }
  };

  const handlePasswordSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwError("");
    if (newPw !== confirmPw) { setPwError("Passwords do not match."); toast.error("Passwords do not match."); return; }
    if (newPw.length < 8) { setPwError("Password must be at least 8 characters."); toast.error("Password must be at least 8 characters."); return; }
    setPwSaving(true);
    try {
      await authService.changePassword(currentPw, newPw);
      setCurrentPw(""); setNewPw(""); setConfirmPw("");
      toast.success("Password changed successfully");
    } catch (err: any) {
      const msg = err?.response?.data?.detail ?? "Failed to change password";
      setPwError(msg);
      toast.error(msg);
    } finally {
      setPwSaving(false);
    }
  };

  return (
    <div className="p-4 lg:p-8 max-w-3xl mx-auto">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-foreground">My Profile</h1>
        <p className="text-muted-foreground text-sm mt-1">Manage your account information and security settings.</p>
      </div>

      {/* Avatar + Role banner */}
      <Card className="border-border mb-6">
        <CardContent className="p-6">
          <div className="flex items-center gap-4">
            <div className="size-16 rounded-full bg-blue-600 flex items-center justify-center text-white text-2xl font-bold shadow">
              {user?.Name?.charAt(0).toUpperCase() ?? "U"}
            </div>
            <div>
              <div className="text-lg font-semibold text-foreground">{user?.Name}</div>
              <div className="text-sm text-muted-foreground">{user?.Email}</div>
              <div className="mt-2">
                <Badge className={`${role.color} hover:${role.color} text-xs font-medium`}>
                  <Shield className="size-3 mr-1" />
                  {role.label}
                </Badge>
              </div>
            </div>
          </div>
          <Separator className="my-4" />
          <p className="text-sm text-muted-foreground">{role.description}</p>
        </CardContent>
      </Card>

      {/* Profile info */}
      <Card className="border-border mb-6">
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <User className="size-4 text-muted-foreground" /> Personal Information
          </CardTitle>
          <CardDescription>Update your display name.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleProfileSave} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label htmlFor="fullName">Full name</Label>
                <Input
                  id="fullName"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="border-border"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="email">Email address</Label>
                <Input
                  id="email"
                  value={user?.Email}
                  disabled
                  className="border-border bg-muted/50 text-muted-foreground"
                />
              </div>
            </div>

            <div className="flex items-center gap-3">
              <Button type="submit" disabled={saving} className="gap-2">
                {saving ? <Loader2 className="size-4 animate-spin" /> : null}
                {saving ? "Saving..." : "Save changes"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Password change */}
      <Card className="border-border">
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <KeyRound className="size-4 text-muted-foreground" /> Change Password
          </CardTitle>
          <CardDescription>Use a strong password you don't use elsewhere.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handlePasswordSave} className="space-y-4">
            {pwError && (
              <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                {pwError}
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="currentPw">Current password</Label>
              <Input id="currentPw" type="password" value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} required className="border-border" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label htmlFor="newPw">New password</Label>
                <Input id="newPw" type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} required className="border-border" placeholder="Min. 8 characters" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="confirmPw">Confirm new password</Label>
                <Input id="confirmPw" type="password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} required className="border-border" />
              </div>
            </div>
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={pwSaving} variant="outline" className="gap-2">
                {pwSaving ? <Loader2 className="size-4 animate-spin" /> : null}
                {pwSaving ? "Updating..." : "Update password"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
