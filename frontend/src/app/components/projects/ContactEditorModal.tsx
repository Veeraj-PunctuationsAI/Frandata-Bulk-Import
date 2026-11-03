import { useState, useEffect, useCallback } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "../ui/dialog";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Trash } from "lucide-react";
import { toast } from "sonner";
import { Contact } from "../../types";


interface ContactEditorModalProps {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  recordId: number | null;
  contacts: Contact[];
  onSave: (contacts: Contact[]) => void;
}

export function ContactEditorModal({
  isOpen,
  onOpenChange,
  recordId,
  contacts,
  onSave,
}: ContactEditorModalProps) {
  const [localContacts, setLocalContacts] = useState<Contact[]>([]);
  const [activeIndex, setActiveIndex] = useState<number>(0);

  useEffect(() => {
    if (isOpen) {
      if (contacts && contacts.length > 0) {
        setLocalContacts(contacts.map(c => ({ ...c })));
      } else {
        setLocalContacts([{
          ContactName: "",
          ContactTitle: "",
          ContactPhone1: "",
          ContactPhone2: "",
          ContactPhoneExt: "",
          ContactEmail1: "",
          ContactEmail2: "",
          ContactLinkedIn: "",
          ContactFacebook: ""
        }]);
      }
      setActiveIndex(0);
    }
  }, [isOpen, contacts]);

  const handleUpdateField = useCallback((index: number, field: keyof Contact, value: string) => {
    setLocalContacts(prev => {
      const next = [...prev];
      next[index] = { ...next[index], [field]: value };
      return next;
    });
  }, []);

  const handleAddContact = useCallback(() => {
    setLocalContacts(prev => {
      const next = [
        ...prev,
        {
          ContactName: "",
          ContactTitle: "",
          ContactPhone1: "",
          ContactPhone2: "",
          ContactPhoneExt: "",
          ContactEmail1: "",
          ContactEmail2: "",
          ContactLinkedIn: "",
          ContactFacebook: ""
        }
      ];
      setActiveIndex(next.length - 1);
      return next;
    });
  }, []);

  const handleRemoveContact = useCallback((index: number) => {
    setLocalContacts(prev => {
      const next = prev.filter((_, i) => i !== index);
      return next;
    });
    setActiveIndex(prev => Math.max(0, Math.min(prev, localContacts.length - 2)));
  }, [localContacts.length]);

  const handleSave = useCallback(() => {
    const cleaned = localContacts.filter(c => c.ContactName && c.ContactName.trim());
    onSave(cleaned);
  }, [localContacts, onSave]);

  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="text-xl font-bold">Manage Contacts</DialogTitle>
          <DialogDescription className="text-sm">
            Add, update, or remove contacts for this record.
          </DialogDescription>
        </DialogHeader>

        {localContacts.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-10 border border-dashed rounded-lg bg-muted/10 border-muted-foreground/30">
            <span className="text-sm text-muted-foreground font-medium mb-3">
              No contacts defined for this record
            </span>
            <Button
              type="button"
              onClick={handleAddContact}
              size="sm"
              className="cursor-pointer"
            >
              + Add Contact
            </Button>
          </div>
        ) : (
          <>
            {/* Tabs */}
            <div className="flex flex-wrap items-center gap-1.5 border-b pb-3 mb-1">
              {localContacts.map((c, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => setActiveIndex(i)}
                  className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-all cursor-pointer ${
                    activeIndex === i
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "bg-muted text-muted-foreground hover:bg-muted/80"
                  }`}
                >
                  {c.ContactName?.trim() || `Contact ${i + 1}`}
                </button>
              ))}
              <button
                type="button"
                onClick={handleAddContact}
                className="px-2.5 py-1.5 text-xs font-medium border border-dashed border-primary/50 text-primary hover:bg-primary/5 rounded-md flex items-center gap-1 cursor-pointer transition-all active:scale-95 bg-transparent"
              >
                + Add Contact
              </button>
            </div>

            {localContacts[activeIndex] && (
              <div className="space-y-4 py-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                    Contact details #{activeIndex + 1}
                  </span>
                  <button
                    type="button"
                    onClick={() => handleRemoveContact(activeIndex)}
                    className="text-xs text-destructive hover:text-destructive/80 font-semibold flex items-center gap-1 cursor-pointer transition-colors"
                  >
                    <Trash className="size-3.5" /> Remove Contact
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5 col-span-2">
                    <label className="text-xs font-semibold text-muted-foreground">Contact Name</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactName || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactName", e.target.value)}
                      placeholder="e.g. John Doe"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Title</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactTitle || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactTitle", e.target.value)}
                      placeholder="e.g. Owner"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Phone 1</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactPhone1 || ""}
                      onChange={(e) => {
                        handleUpdateField(activeIndex, "ContactPhone1", e.target.value);
                      }}
                      placeholder="e.g. 555-555-5555"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Phone 2</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactPhone2 || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactPhone2", e.target.value)}
                      placeholder="e.g. 555-555-6666"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Phone Ext</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactPhoneExt || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactPhoneExt", e.target.value)}
                      placeholder="e.g. 123"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Email 1</label>
                    <Input
                      type="email"
                      value={localContacts[activeIndex].ContactEmail1 || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactEmail1", e.target.value)}
                      placeholder="e.g. john.doe@example.com"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Email 2</label>
                    <Input
                      type="email"
                      value={localContacts[activeIndex].ContactEmail2 || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactEmail2", e.target.value)}
                      placeholder="e.g. info@example.com"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">LinkedIn</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactLinkedIn || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactLinkedIn", e.target.value)}
                      placeholder="e.g. linkedin.com/in/john-doe"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-muted-foreground">Facebook</label>
                    <Input
                      type="text"
                      value={localContacts[activeIndex].ContactFacebook || ""}
                      onChange={(e) => handleUpdateField(activeIndex, "ContactFacebook", e.target.value)}
                      placeholder="e.g. facebook.com/john.doe"
                    />
                  </div>
                </div>
              </div>
            )}
          </>
        )}

        <DialogFooter className="mt-4">
          <Button
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
            className="cursor-pointer"
          >
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={handleSave}
            className="cursor-pointer bg-primary text-primary-foreground hover:bg-primary/90"
          >
            Save Changes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
