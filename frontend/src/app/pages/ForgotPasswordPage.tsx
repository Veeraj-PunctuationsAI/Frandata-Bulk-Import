import { useState } from "react";
import { Link } from "react-router";
import { ArrowLeft, Building2, Mail, Loader2, CheckCircle2 } from "lucide-react";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "../components/ui/card";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    // Endpoint will be added later — simulate for now
    await new Promise((r) => setTimeout(r, 1200));
    setLoading(false);
    setSubmitted(true);
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-primary via-primary/80 to-primary flex items-center justify-center p-4">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-14 h-14 bg-blue-600 rounded-2xl mb-4 shadow-lg">
            <Building2 className="size-7 text-white" />
          </div>
          <h1 className="text-2xl font-bold text-white">Franchisee Import Tool</h1>
          <p className="text-muted-foreground text-sm mt-1">Reset your password</p>
        </div>

        <Card className="border-border bg-foreground/90/60 backdrop-blur shadow-2xl">
          <CardHeader className="pb-4">
            <CardTitle className="text-white text-xl">Forgot password?</CardTitle>
            <CardDescription className="text-muted-foreground">
              Enter your email and we'll send you a reset link.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {submitted ? (
              <div className="text-center py-4 space-y-4">
                <div className="inline-flex items-center justify-center w-14 h-14 bg-green-900/40 rounded-full">
                  <CheckCircle2 className="size-7 text-green-400" />
                </div>
                <div>
                  <p className="text-white font-medium">Check your inbox</p>
                  <p className="text-muted-foreground text-sm mt-1">
                    If <span className="text-muted-foreground">{email}</span> is registered, you'll
                    receive a password reset link shortly.
                  </p>
                </div>
                <Link to="/login">
                  <Button variant="outline" className="w-full border-border text-muted-foreground hover:text-white mt-2">
                    Back to Sign In
                  </Button>
                </Link>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="email" className="text-muted-foreground text-sm">
                    Email address
                  </Label>
                  <div className="relative">
                    <Mail className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
                    <Input
                      id="email"
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="you@company.com"
                      className="bg-muted border-border text-white placeholder:text-muted-foreground focus:border-blue-500 pl-10"
                    />
                  </div>
                </div>

                <Button
                  type="submit"
                  className="w-full bg-blue-600 hover:bg-primary text-white font-medium h-10"
                  disabled={loading}
                >
                  {loading ? (
                    <><Loader2 className="size-4 animate-spin mr-2" />Sending...</>
                  ) : (
                    "Send reset link"
                  )}
                </Button>

                <Link to="/login">
                  <Button variant="ghost" className="w-full text-muted-foreground hover:text-white gap-2">
                    <ArrowLeft className="size-4" /> Back to Sign In
                  </Button>
                </Link>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
