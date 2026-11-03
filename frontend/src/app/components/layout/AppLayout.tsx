import { useState } from "react";
import { Outlet, NavLink, useNavigate, useLocation } from "react-router";
import { useTheme } from "next-themes";
import {
  LayoutDashboard,
  FileSpreadsheet,
  Layers,
  Building2,
  Store,
  FileEdit,
  BarChart3,
  Settings,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  Menu,
  X,
  User,
  LogOut,
  KeyRound,
  ShieldCheck,
} from "lucide-react";
import { Button } from "../ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "../ui/tooltip";
import { useAuthStore } from "../../store/authStore";
import { UserRole } from "../../types";
import ImportProgressToast from "../ui/ImportProgressToast";
import { toast } from "sonner";
import { history } from "../../lib/history";

const roleMeta: Record<UserRole, { label: string; badge: string }> = {
  admin:    { label: "Administrator", badge: "bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300" },
  reviewer: { label: "Reviewer",      badge: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300" },
  uploader: { label: "Uploader",      badge: "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300" },
};

interface NavItem {
  path: string;
  label: string;
  shortLabel?: string;
  icon: React.ElementType;
  roles?: UserRole[];
}

const mainNavItems: NavItem[] = [
  { path: "/",         label: "Dashboard", shortLabel: "Dashboard", icon: LayoutDashboard },
  { path: "/projects", label: "Projects",  shortLabel: "Projects",  icon: FileSpreadsheet },
  { path: "/report",   label: "Report",    shortLabel: "Report",    icon: BarChart3, roles: ["admin"] },
];

const operationsSubNav = [
  { path: "/operations/unit_address",   label: "Unit Address",  shortLabel: "Unit\nAddress",    icon: Store },
  { path: "/operations/hq_address",     label: "HQ Address",    shortLabel: "HQ\nAddress",      icon: Building2 },
  { path: "/operations/partial_update", label: "Partial Update", shortLabel: "Partial\nUpdate", icon: FileEdit },
];

const bottomNavItems: NavItem[] = [
  { path: "/settings", label: "Settings", shortLabel: "Settings", icon: Settings, roles: ["admin"] },
];

function NavItemLink({
  item,
  onClick,
}: {
  item: NavItem;
  onClick?: () => void;
}) {
  const Icon = item.icon;
  const shortText = item.shortLabel || item.label;

  return (
    <Tooltip delayDuration={300}>
      <TooltipTrigger asChild>
        <NavLink
          to={item.path}
          end={item.path === "/"}
          onClick={onClick}
          className={({ isActive }) =>
            `relative flex flex-col items-center justify-center text-center gap-1.5 py-2.5 px-2 rounded-xl transition-all duration-150 w-full cursor-pointer select-none group ${
              isActive
                ? "bg-primary/12 text-primary dark:bg-primary/25 dark:text-primary font-bold shadow-xs"
                : "text-slate-500 hover:bg-slate-100/80 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800/60 dark:hover:text-slate-200 font-medium"
            }`
          }
        >
          {({ isActive }) => (
            <>
              {isActive && (
                <span className="absolute -left-2 top-2 bottom-2 w-1 rounded-r-full bg-primary shadow-xs" />
              )}
              <Icon className={`size-5 shrink-0 transition-transform duration-150 ${isActive ? "text-primary scale-105" : "text-slate-400 dark:text-slate-500 group-hover:text-slate-600"}`} />
              <span className={`text-[10px] tracking-wide w-full text-center leading-tight whitespace-pre-line ${isActive ? "text-primary font-bold" : "text-slate-500 dark:text-slate-400 font-medium"}`}>
                {shortText}
              </span>
            </>
          )}
        </NavLink>
      </TooltipTrigger>
      <TooltipContent side="right" className="font-medium text-xs">
        <p>{item.label}</p>
      </TooltipContent>
    </Tooltip>
  );
}

export default function AppLayout() {
  const [mobileMenuOpen, setMobileMenuOpen]   = useState(false);
  const { user, logout, hasRole } = useAuthStore();
  const navigate = useNavigate();
  history.navigate = navigate;
  const location = useLocation();
  const meta = roleMeta[user?.Role ?? "uploader"];

  const visibleMainNav   = mainNavItems.filter(item => !item.roles || hasRole(...item.roles));
  const visibleBottomNav = bottomNavItems.filter(item => !item.roles || hasRole(...item.roles));

  const handleLogout = () => {
    logout();
    toast.success("You have been signed out");
    navigate("/login", { replace: true });
  };

  return (
    <TooltipProvider>
      <div className="flex h-screen bg-muted/50 dark:bg-slate-950">
        {/* Mobile overlay */}
        {mobileMenuOpen && (
          <div
            className="fixed inset-0 bg-black/50 z-40 lg:hidden"
            onClick={() => setMobileMenuOpen(false)}
          />
        )}

        {/* Desktop Sidebar Spacer */}
        <div className="hidden lg:block w-24 shrink-0" />

        {/* Sidebar */}
        <aside
          className={`
            bg-white dark:bg-background border-r border-border dark:border-border
            text-foreground dark:text-muted-foreground flex flex-col
            fixed inset-y-0 left-0 z-50 w-24 shadow-none
            ${mobileMenuOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"}
          `}
        >
          {/* Logo Header */}
          <div className="h-16 flex items-center justify-center shrink-0 overflow-hidden px-2">
            <div className="size-10 flex items-center justify-center shrink-0">
              <img
                src="/assets/images/frandata_logo.jpg"
                alt="FranData Logo"
                className="size-8.5 rounded object-contain"
              />
            </div>
            <button
              onClick={() => setMobileMenuOpen(false)}
              className="lg:hidden p-1.5 rounded-lg hover:bg-muted dark:hover:bg-primary/90 transition-colors ml-auto text-muted-foreground"
            >
              <X className="size-5" />
            </button>
          </div>

          {/* Main Navigation */}
          <nav className="flex-1 py-3 px-2.5 space-y-2 overflow-y-auto overflow-x-hidden">
            {visibleMainNav.map((item) => (
              <NavItemLink
                key={item.path}
                item={item}
                onClick={() => setMobileMenuOpen(false)}
              />
            ))}

            {/* Operations Section Divider & Items */}
            <div className="pt-2 space-y-2 border-t border-border/40 mt-2">
              {operationsSubNav.map((sub) => (
                <NavItemLink
                  key={sub.path}
                  item={sub}
                  onClick={() => setMobileMenuOpen(false)}
                />
              ))}
            </div>
          </nav>

          {/* Bottom Section */}
          <div className="border-t border-border dark:border-border p-2.5 space-y-2">
            {visibleBottomNav.map((item) => (
              <NavItemLink
                key={item.path}
                item={item}
                onClick={() => setMobileMenuOpen(false)}
              />
            ))}
          </div>
        </aside>

        {/* Main content */}
        <div className="flex-1 flex flex-col overflow-hidden min-w-0">
          {/* Top header */}
          <header className="h-16 bg-white dark:bg-background border-b border-border dark:border-border flex items-center justify-between px-4 lg:px-6 shrink-0">
            <div className="flex items-center gap-3">
              <Button
                variant="ghost"
                size="icon"
                className="lg:hidden"
                onClick={() => setMobileMenuOpen(true)}
              >
                <Menu className="size-5" />
              </Button>
              <div className="flex items-center gap-2.5 min-w-0">
                <img
                  src="/assets/images/frandata_logo.jpg"
                  alt="FranData Logo"
                  className="size-8 rounded object-contain shrink-0 lg:hidden"
                />
                <span className="font-semibold text-sm lg:text-base truncate text-primary dark:text-white leading-tight">
                  Bulk Import Tool
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2">

              {/* Profile dropdown */}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button className="flex items-center gap-2 lg:gap-3 pl-2 lg:pl-4 border-l border-border dark:border-border focus:outline-none">
                    <div className="text-right hidden sm:block">
                      <div className="text-sm font-medium text-foreground dark:text-muted">{user?.Name}</div>
                      <div className={`text-xs font-medium px-1.5 py-0.5 rounded-full inline-block ${meta.badge}`}>
                        {meta.label}
                      </div>
                    </div>
                    <div className="size-8 lg:size-9 rounded-full bg-primary dark:bg-primary flex items-center justify-center text-white font-bold text-sm cursor-pointer">
                      {user?.Name?.charAt(0)?.toUpperCase() ?? "U"}
                    </div>
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                  <DropdownMenuLabel>
                    <div className="font-medium">{user?.Name}</div>
                    <div className="text-xs text-muted-foreground font-normal mt-0.5">{user?.Email}</div>
                  </DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem onClick={() => navigate("/profile")} className="cursor-pointer gap-2">
                      <User className="size-4 text-muted-foreground" /> My Profile
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => navigate("/profile")} className="cursor-pointer gap-2">
                      <KeyRound className="size-4 text-muted-foreground" /> Change Password
                    </DropdownMenuItem>
                    {hasRole("admin") && (
                      <DropdownMenuItem onClick={() => navigate("/settings")} className="cursor-pointer gap-2">
                        <ShieldCheck className="size-4 text-muted-foreground" /> Admin Settings
                      </DropdownMenuItem>
                    )}
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    onClick={handleLogout}
                    className="cursor-pointer gap-2 text-red-600 focus:text-red-600 focus:bg-red-50"
                  >
                    <LogOut className="size-4" /> Sign Out
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </header>

          {/* Page content */}
          <main className="flex-1 overflow-auto">
            <ImportProgressToast />
            <Outlet />
          </main>
        </div>
      </div>
    </TooltipProvider>
  );
}
