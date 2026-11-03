import { useNavigate } from "react-router";
import { FileText, Clock, CheckCircle2, AlertCircle } from "lucide-react";
import { ProjectResponse } from "../../types";
import { SUB_TYPE_LABEL, STATUS_STYLE } from "../../constants/records";

interface ProjectCardProps {
  project: ProjectResponse;
}

export default function ProjectCard({ project }: ProjectCardProps) {
  const navigate = useNavigate();

  const pending = Math.max(
    0,
    project.TotalRows - project.ProcessedRows - project.ApprovedCount - project.RejectedCount,
  );

  const uploadDate = new Date(project.CreatedAt).toLocaleDateString(undefined, {
    year: "numeric", month: "short", day: "numeric",
  });

  const statusLabel = project.Status.charAt(0).toUpperCase() + project.Status.slice(1);
  const statusStyle = STATUS_STYLE[project.Status] ?? "bg-slate-100 text-slate-500";

  // Trim the PROJ-timestamp- prefix so the displayed name is just the original filename
  const displayName = project.FileName;

  return (
    <div
      onClick={() => navigate(`/projects/${project.ProjectId}`)}
      className="group relative bg-white border border-border rounded-xl p-5 cursor-pointer
                 hover:border-primary hover:shadow-md transition-all duration-150 flex flex-col gap-4"
    >
      {/* Header */}
      <div className="flex items-start gap-3">
        <div className="size-10 rounded-lg bg-violet-50 flex items-center justify-center shrink-0 group-hover:bg-violet-100 transition-colors">
          <FileText className="size-5 text-violet-600" />
        </div>
        <div className="min-w-0 flex-1">
          <p
            className="font-semibold text-foreground text-sm leading-snug truncate"
            title={displayName}
          >
            {displayName}
          </p>
          <div className="flex items-center gap-1.5 mt-1 flex-wrap">
            {project.SubType && (
              <span className="text-[10px] font-semibold bg-violet-100 text-violet-700 px-1.5 py-0.5 rounded">
                {SUB_TYPE_LABEL[project.SubType] ?? project.SubType}
              </span>
            )}
            <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${statusStyle}`}>
              {statusLabel}
            </span>
          </div>
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-3 gap-2 text-center">
        <div className="bg-muted/50 rounded-lg py-2">
          <p className="text-lg font-bold text-foreground">{project.TotalRows.toLocaleString()}</p>
          <p className="text-[10px] text-muted-foreground mt-0.5">Total Rows</p>
        </div>
        <div className="bg-green-50 rounded-lg py-2">
          <p className="text-lg font-bold text-green-700">{project.ApprovedCount.toLocaleString()}</p>
          <p className="text-[10px] text-green-600 mt-0.5">Approved</p>
        </div>
        <div className={`rounded-lg py-2 ${pending > 0 ? "bg-amber-50" : "bg-muted/50"}`}>
          <p className={`text-lg font-bold ${pending > 0 ? "text-amber-600" : "text-muted-foreground"}`}>
            {pending.toLocaleString()}
          </p>
          <p className={`text-[10px] mt-0.5 ${pending > 0 ? "text-amber-500" : "text-muted-foreground"}`}>
            Pending
          </p>
        </div>
      </div>

      {/* Footer */}
      <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
        <Clock className="size-3 shrink-0" />
        <span>{uploadDate}</span>
        {project.RejectedCount > 0 && (
          <>
            <span className="mx-1">·</span>
            <AlertCircle className="size-3 shrink-0 text-red-400" />
            <span className="text-red-500">{project.RejectedCount} rejected</span>
          </>
        )}
        {project.Status === "completed" && (
          <>
            <span className="mx-1">·</span>
            <CheckCircle2 className="size-3 shrink-0 text-green-500" />
            <span className="text-green-600">Applied</span>
          </>
        )}
      </div>
    </div>
  );
}
