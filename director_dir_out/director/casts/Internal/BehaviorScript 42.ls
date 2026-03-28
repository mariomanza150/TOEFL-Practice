on exitFrame
  global gnum, gcorrectcount, gnumWrong, gQuestWrong, gQuestOrder
  put "You have answered " into field "Status"
  put string(gcorrectcount) after field "Status"
  put " out of " after field "Status"
  put string(count(gQuestOrder)) after field "Status"
  put " questions correctly." after field "Status"
  set the textFont of member "WrongCats" to "FixedSys"
  set gnumWrong to count(gQuestWrong)
  if gnumWrong > 0 then
    set the visible of sprite 2 to 1
    set the visible of sprite 7 to 1
  else
    set the visible of sprite 2 to 0
    set the visible of sprite 7 to 0
  end if
  set the visible of sprite 43 to 0
  set the visible of sprite 44 to 0
end
