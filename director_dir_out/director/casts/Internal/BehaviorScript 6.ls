global gChoice, gChoiceStart, gChoiceEnd, gnumAnswers, goffsets

on mouseUp
  set lpos to the mouseChar
  set n1 to 1
  set gChoice to -1
  repeat with lcount = gnumAnswers down to 0
    set ls to 1 + value(char n1 to n1 + 4 of goffsets)
    set n1 to n1 + 5
    set le to 1 + value(char n1 to n1 + 4 of goffsets)
    if (lpos >= ls) and (lpos <= le) then
      set gChoice to gnumAnswers - lcount + 1
      set gChoiceStart to ls
      set gChoiceEnd to le
    end if
    set n1 to n1 + 5
  end repeat
  if gChoice > -1 then
    hiLiChoice()
    set the visible of sprite 61 to 0
  end if
end

on hiLiChoice
  set loc1 to charPosToLoc(member "onstage", gChoiceStart)
  set loc2 to charPosToLoc(member "onstage", gChoiceEnd)
  set q to lineHeight(member "onstage", 1)
  if the machineType = 256 then
    set fh to -((q + q + 1) / 3)
  else
    set fh to -((q + q + 1) / 2)
  end if
  set loc2 to loc2 + point(1, fh) + the loc of sprite 5
  set loc1 to loc1 + point(0, 3) + the loc of sprite 5
  set the rect of sprite 21 to rect(loc1, loc2)
  set the rect of sprite 22 to rect(loc1, loc2)
  set the visible of sprite 21 to 1
  set the visible of sprite 22 to 1
end
