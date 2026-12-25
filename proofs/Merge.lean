abbrev Disk (α : Type) := String → Option α

variable {α : Type} [DecidableEq α]

def write (d : Disk α) (p : String) (c : α) : Disk α :=
  fun q => if q = p then some c else d q

def place (fresh : Disk α → String → String) (sent : Disk α) (d : Disk α) (r : String × α) : Disk α :=
  match d r.1 with
  | none => write d r.1 r.2
  | some mine =>
    if sent r.1 = some mine then write d r.1 r.2
    else write d (fresh d r.1) r.2

def bringBack (fresh : Disk α → String → String) (sent d : Disk α) (results : List (String × α)) : Disk α :=
  results.foldl (place fresh sent) d

theorem place_keeps_local_work (fresh : Disk α → String → String) (free : ∀ (d : Disk α) (p : String), d (fresh d p) = none)
    (sent d : Disk α) (r : String × α) (q : String) (c : α)
    (here : d q = some c) (unsent : sent q ≠ some c) : (place fresh sent d r : Disk α) q = some c := by
  cases h : d r.1 with
  | none =>
    have ne : q ≠ r.1 := by intro e; rw [e, h] at here; cases here
    simp [place, h, write, ne, here]
  | some mine =>
    by_cases s : sent r.1 = some mine
    · have ne : q ≠ r.1 := by
        intro e
        rw [e, h] at here
        rw [e, s] at unsent
        exact unsent here
      simp [place, h, s, write, ne, here]
    · have ne : q ≠ fresh d r.1 := by intro e; rw [e, free d r.1] at here; cases here
      simp [place, h, s, write, ne, here]

theorem local_work_is_never_lost (fresh : Disk α → String → String) (free : ∀ (d : Disk α) (p : String), d (fresh d p) = none)
    (sent : Disk α) (results : List (String × α)) (d : Disk α) (q : String) (c : α)
    (here : d q = some c) (unsent : sent q ≠ some c) : (bringBack fresh sent d results : Disk α) q = some c := by
  induction results generalizing d with
  | nil => exact here
  | cons r rest ih => exact ih _ (place_keeps_local_work fresh free sent d r q c here unsent)

theorem result_is_always_delivered (fresh : Disk α → String → String) (sent d : Disk α) (r : String × α) :
    ∃ name, (place fresh sent d r : Disk α) name = some r.2 := by
  cases h : d r.1 with
  | none => exact ⟨r.1, by simp [place, h, write]⟩
  | some mine =>
    by_cases s : sent r.1 = some mine
    · exact ⟨r.1, by simp [place, h, s, write]⟩
    · exact ⟨fresh d r.1, by simp [place, h, s, write]⟩

def fixedName (_ : Disk α) (p : String) : String := p ++ ".borrowram"

theorem one_fixed_name_loses_work :
    ∃ (d : Disk Nat) (r : String × Nat), d "a.borrowram" = some 1 ∧ (place fixedName (fun _ => none) d r : Disk Nat) "a.borrowram" ≠ some 1 :=
  ⟨fun _ => some 1, ("a", 2), rfl, by decide⟩

#print axioms local_work_is_never_lost
#print axioms result_is_always_delivered
#print axioms one_fixed_name_loses_work
