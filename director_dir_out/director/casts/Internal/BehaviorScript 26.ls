on exitFrame
  go(the frame)
  continueOpt()
end

on continueOpt
  if rollOver(18) then
    set the member of sprite 18 to "continueHL"
  else
    set the member of sprite 18 to "continue"
  end if
end
