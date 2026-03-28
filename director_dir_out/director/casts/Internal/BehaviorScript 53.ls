on exitFrame
  if rollOver(40) then
    set the member of sprite 40 to "HelpHL"
  else
    set the member of sprite 40 to "Help"
  end if
  if rollOver(43) then
    set the member of sprite 43 to "NextReviewHL"
  else
    set the member of sprite 43 to "Next"
  end if
  if rollOver(41) then
    set the member of sprite 41 to "QuitHL"
  else
    set the member of sprite 41 to "Quit"
  end if
  go(the frame)
end
