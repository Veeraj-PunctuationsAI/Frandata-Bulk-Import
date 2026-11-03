import { useNavigate } from "react-router";
import { Building2, FileText, Layers } from "lucide-react";
import { BrandResponse } from "../../types";
import { FILE_TYPE_LABEL } from "../../constants/records";

interface BrandCardProps {
  brand: BrandResponse;
}

export default function BrandCard({ brand }: BrandCardProps) {
  const navigate = useNavigate();

  const autoProcessed =
    brand.ExactMatches + brand.NormalizedMatches + brand.AiResolved + brand.FuzzyMatches;

  return (
    <div
      onClick={() => navigate(
        brand.FileType
          ? `/brands/${encodeURIComponent(brand.BrandName)}?fileType=${brand.FileType}`
          : `/brands/${encodeURIComponent(brand.BrandName)}`
      )}
      className="group relative bg-white border border-border rounded-xl p-5 cursor-pointer h-full
                 hover:border-primary hover:shadow-md transition-all duration-150 flex flex-col gap-4"
    >

      <div className="flex items-start gap-3 pr-20 min-h-[56px]">
        <div className="size-10 rounded-lg bg-blue-50 flex items-center justify-center shrink-0 group-hover:bg-blue-100 transition-colors">
          <Building2 className="size-5 text-blue-600" />
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
          <h3 className="font-semibold text-foreground text-sm leading-snug line-clamp-2">
            {brand.BrandName}
          </h3>
          {brand.Fruns && (
              <span className="text-[10px] font-semibold bg-blue-100 text-blue-700 px-1.5 py-0.5 rounded">
                ({brand.Fruns})
              </span>
            )}
          </div>
          
          <div className="flex items-center gap-1.5 mt-0.5 flex-wrap">
            {brand.FileType && (
              <p className="text-xs text-muted-foreground">
                {FILE_TYPE_LABEL[brand.FileType] ?? brand.FileType}
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2 text-center mt-auto">
        <div className="bg-muted/50 rounded-lg py-2">
          <p className="text-lg font-bold text-foreground">{brand.TotalRows.toLocaleString()}</p>
          <p className="text-[10px] text-muted-foreground mt-0.5">Total Rows</p>
        </div>
        <div className="bg-green-50 rounded-lg py-2">
          <p className="text-lg font-bold text-green-700">{autoProcessed.toLocaleString()}</p>
          <p className="text-[10px] text-green-600 mt-0.5">Auto-Matched</p>
        </div>
        <div className="bg-yellow-50 rounded-lg py-2">
          <p className="text-lg font-bold text-yellow-700">{brand.NeedReview.toLocaleString()}</p>
          <p className="text-[10px] text-yellow-600 mt-0.5">Need Review</p>
        </div>
      </div>

      <div className="flex items-center justify-between text-xs text-muted-foreground border-t border-border pt-3">
        <span className="flex items-center gap-1">
          <Layers className="size-3" />
          {brand.ImportCount} import{brand.ImportCount !== 1 ? "s" : ""}
        </span>
        <span className="flex items-center gap-1">
          <FileText className="size-3" />
          {brand.NewRecords.toLocaleString()} new
        </span>
      </div>
    </div>
  );
}
