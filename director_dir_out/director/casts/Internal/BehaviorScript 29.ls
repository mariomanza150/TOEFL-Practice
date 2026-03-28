on exitFrame
  global gnumWrong
  if gnumWrong > 0 then
    if rollOver(7) then
      set the member of sprite 7 to "ReviewHL"
    else
      set the member of sprite 7 to "Review"
    end if
  end if
  if rollOver(8) then
    set the member of sprite 8 to "Take?HL"
  else
    set the member of sprite 8 to "Take?"
  end if
  if rollOver(9) then
    set the member of sprite 9 to "QuitHL"
  else
    set the member of sprite 9 to "Quit"
  end if
  go(the frame)
end
