on exitFrame
  global gqbuffer, gLevel, gnum, gqtype, gcat, gCorrectChoiceText, gUserChoiceText, gcorrecthlp
  fetchQuestion()
  put "Test " into field "Status"
  put string(gLevel) after field "Status"
  put " Question " after field "Status"
  put string(gnum) after field "Status"
  put gqbuffer into field "onstage"
  setUnderline()
  put gCorrectChoiceText into field "CorrectAnswer"
  put gUserChoiceText into field "UserAnswer"
  put gcorrecthlp into field "CorrectHelp"
  put gcat into field "Category"
  if gqtype = 2 then
    set the visible of sprite 10 to 1
  else
    set the visible of sprite 10 to 0
  end if
end
