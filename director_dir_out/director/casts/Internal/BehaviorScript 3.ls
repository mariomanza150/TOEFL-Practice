on exitFrame
  global gLevel, gqnum, gChoice, gnum, gQuestWrong, gQuestOrder, gcorrectcount, gWLinecnt, gWLine
  set gChoice to -1
  set gqnum to 0
  set gnum to 0
  set gcorrectcount to 0
  set gWLinecnt to 0
  set gWLine to 1
  set the visible of sprite 21 to 0
  set the visible of sprite 22 to 0
  set the member of sprite 42 to "quit"
  set the member of sprite 43 to "answerconfirm"
  set the visible of sprite 43 to 1
  set the member of sprite 44 to "nexthl"
  set the visible of sprite 44 to 1
  updateStage()
  put EMPTY into field "WrongCats"
  put EMPTY into field "ListNum"
  repeat with e = 1 to 20
    put e into item e of field "ListNum"
  end repeat
  deleteAll(gQuestWrong)
  deleteAll(gQuestOrder)
  nextquest()
end
