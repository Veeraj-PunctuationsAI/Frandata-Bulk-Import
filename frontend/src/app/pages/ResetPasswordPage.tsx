import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Building2, Eye, EyeOff, Loader2, CheckCircle2 } from "lucide-react";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "../components/ui/card";

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setError("");
    setLoading(true);
    // Endpoint TBD — simulate
    await new Promise((r) => setTimeout(r, 1200));
    setLoading(false);
    setDone(true);
  };

  if (!token) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-primary via-primary/80 to-primary flex items-center justify-center p-4">
        <Card className="border-border bg-foreground/90/60 max-w-md w-full">
          <CardContent className="p-8 text-center">
            <p className="text-red-400 font-medium">Invalid or expired reset link.</p>
            <Link to="/forgot-password">
              <Button variant="outline" className="mt-4 border-border text-muted-foreground">
                Request a new link
              </Button>
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-primary via-primary/80 to-primary flex items-center justify-center p-4">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-14 h-14 bg-blue-600 rounded-2xl mb-4 shadow-lg">
            <Building2 className="size-7 text-white" />
          </div>
          <h1 className="text-2xl font-bold text-white">Franchisee Import Tool</h1>
        </div>

        <Card className="border-border bg-foreground/90/60 backdrop-blur shadow-2xl">
          <CardHeader className="pb-4">
            <CardTitle className="text-white text-xl">Set new password</CardTitle>
            <CardDescription className="text-muted-foreground">
              Choose a strong password for your account.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {done ? (
              <div className="text-center py-4 space-y-4">
                <div className="inline-flex items-center justify-center w-14 h-14 bg-green-900/40 rounded-full">
                  <CheckCircle2 className="size-7 text-green-400" />
                </div>
                <div>
                  <p className="text-white font-medium">Password updated!</p>
                  <p className="text-muted-foreground text-sm mt-1">You can now sign in with your new password.</p>
                </div>
                <Link to="/login">
                  <Button className="w-full bg-blue-600 hover:bg-primary text-white mt-2">
                    Go to Sign In
                  </Button>
                </Link>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4">
                {error && (
                  <div className="bg-red-900/40 border border-red-700 text-red-300 text-sm px-4 py-3 rounded-lg">
                    {error}
                  </div>
                )}

                <div className="space-y-1.5">
                  <Label htmlFor="password" className="text-muted-foreground text-sm">New password</Label>
                  <div className="relative">
                    <Input
                      id="password"
                      type={showPw ? "text" : "password"}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Min. 8 characters"
                      className="bg-muted border-border text-white placeholder:text-muted-foreground focus:border-blue-500 pr-10"
                    />
                    <button type="button" onClick={() => setShowPw(!showPw)} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-muted-foreground">
                      {showPw ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                    </button>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="confirm" className="text-muted-foreground text-sm">Confirm password</Label>
                  <Input
                    id="confirm"
                    type="password"
                    required
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    placeholder="Repeat new password"
                    className="bg-muted border-border text-white placeholder:text-muted-foreground focus:border-blue-500"
                  />
                </div>

                <Button type="submit" className="w-full bg-blue-600 hover:bg-primary text-white font-medium h-10" disabled={loading}>
                  {loading ? <><Loader2 className="size-4 animate-spin mr-2" />Updating...</> : "Update password"}
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
