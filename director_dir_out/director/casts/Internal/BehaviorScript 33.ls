global lst, lpos, gChoiceStart, gChoiceEnd, gLevel

on exitFrame
  if rollOver(5) then
    findTestChoice()
  end if
  go(the frame)
end

on findTestChoice
  set lpos to the mouseWord
  if lpos > 0 then
    if lpos < 151 then
      set gLevel to lpos
      set gChoiceStart to ((gLevel - 1) * 5) + 3
      set gChoiceEnd to gChoiceStart + 1
      if lpos > 99 then
        set gChoiceStart to gChoiceStart - 1
      end if
    end if
  end if
  if gLevel > -1 then
    hiLiTestChoice()
  else
    set the visible of sprite 21 to 0
    set the visible of sprite 22 to 0
  end if
  updateStage()
end

on hiLiTestChoice
  global gLastLevel
  if gLastLevel <> gLevel then
    set gLastLevel to gLevel
    set loc1 to charPosToLoc(member "menu", gChoiceStart)
    set loc2 to charPosToLoc(member "menu", gChoiceEnd)
    set q to lineHeight(member "menu", 2)
    set fh to -((q + q + 1) / 3)
    if the machineType = 256 then
      set fh to -((q + q + 1) / 3)
      set loc1 to loc1 + point(-4, 3) + the loc of sprite 5
    else
      set fh to -((q + q + 1) / 2)
      set loc1 to loc1 + point(-4, 0) + the loc of sprite 5
    end if
    set loc2 to loc2 + point(11, fh) + the loc of sprite 5
    set the rect of sprite 21 to rect(loc1, loc2)
    set the rect of sprite 22 to rect(loc1, loc2)
  end if
  set the visible of sprite 21 to 1
  set the visible of sprite 22 to 1
end
