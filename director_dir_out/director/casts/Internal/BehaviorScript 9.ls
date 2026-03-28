on exitFrame
  if rollOver(42) then
    set the member of sprite 42 to "QuitHL"
  else
    set the member of sprite 42 to "Quit"
  end if
  go(the frame)
end
